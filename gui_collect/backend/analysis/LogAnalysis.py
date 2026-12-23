import os
import re
import time
import logging
from collections import defaultdict
from pathlib import Path
from typing import Optional, Union

from gui_collect.backend.utils.buffer_utils.structs import BufferType

from .log_cache import load_parsed_log
from .structs import Component, ID_Data, Texture, TextureSource
from .texture_bleed import is_texture_bleed, mark_texture_bleed


DIR_TEXTURE_PATTERN = re.compile(r"^(\d{6})-ps-t(\d+)=(!.!=)?([a-f0-9]{8})")
logger = logging.getLogger(__name__)


class LogAnalysis:
    def __init__(self, frame_analysis_path: Path, require_files: bool = True) -> None:
        # Tracing from the log alone must work on a folder that holds no dumped files.
        self.require_files = require_files
        self.frame_analysis_path = frame_analysis_path
        # Shared with other instances through the cache, so it must stay read-only.
        self.log_data = load_parsed_log(
            self.frame_analysis_path / "log.txt", parse_frame_analysis_log_file
        )

        self._hash_types: dict[str, BufferType] = {}
        self._draw_ids: dict[tuple[BufferType, str], list[str]] = defaultdict(list)
        self._shader_hashes: dict[tuple[str, str], str] = {}
        self._index_draws()

        self._texture_dhashes = self._index_texture_dhashes()
        self._texture_sources: dict[Union[Path, tuple[int, int]], TextureSource] = {}
        self._directory_textures: Optional[dict[str, list[tuple[Path, re.Match[str]]]]] = None
        self.missing_texture_count = 0

    def extract(
        self,
        extract_component: Component,
        component_hash: str,
        component_hash_type: Optional[BufferType] = None,
        game: str = "zzz",
        reverse_shapekeys: bool = False,
    ) -> None:
        st = time.time()
        if not component_hash_type:
            component_hash_type = self.guess_hash_type(component_hash)
            if not component_hash_type:
                logger.error(
                    'ERROR: Failed to find hash "%s" in FrameAnalysis log file.',
                    component_hash,
                )
                raise ZeroDivisionError()
            if component_hash_type not in [BufferType.IB, BufferType.Draw_VB, BufferType.Blend_VB]:
                logger.error(
                    'ERROR: Hash "%s" should be an IB, Draw, or Blend hash.', component_hash
                )
                raise ZeroDivisionError()

        self.set_relevant_ids(extract_component, component_hash, component_hash_type)
        self.set_draw_data(extract_component)

        if self.try_collect_indirect_cs_posing(extract_component):
            logger.debug('Collected pre-draw buffers via indirect CS posing')

        elif pose_id := self.get_pose_id(extract_component):
            self.set_prepose_data(extract_component, pose_id)
            if reverse_shapekeys:
                self.set_shapekey_data(extract_component, pose_id)

        elif root_pose_id_pair := self.get_cs_pose_id(extract_component):
            self.set_cs_prepose_data(
                extract_component, root_pose_id_pair[0], root_pose_id_pair[1]
            )

        if (
            extract_component.options.get("collect_texture_data")
            or extract_component.options.get("collect_texture_hashes")
        ):
            self.set_textures_id(extract_component, game)
            self.collect_textures(extract_component)

        if self.require_files:
            self.check_analysis(extract_component)
        logger.info("Log Based Extraction Done: {:.6}s".format(time.time() - st))

    def _index_draws(self) -> None:
        for draw_id, draw in (self.log_data or {}).items():
            vertex_buffers = draw.get("IASetVertexBuffers", {})
            index_hash = draw.get("IASetIndexBuffer")
            bindings = (
                (BufferType.IB, index_hash),
                (BufferType.Draw_VB, vertex_buffers.get("0")),
                (BufferType.Blend_VB, vertex_buffers.get("2")),
            )

            # Hash guessing preserves draw order even for a blend-only pose draw.
            for resource_type, resource_hash in bindings:
                if resource_hash is None:
                    continue
                self._hash_types.setdefault(resource_hash, resource_type)
                if resource_type != BufferType.Blend_VB or index_hash is not None:
                    self._draw_ids[resource_type, resource_hash].append(draw_id)

    def guess_hash_type(self, target_hash: str) -> Optional[BufferType]:
        return self._hash_types.get(target_hash)

    def _index_texture_dhashes(self) -> dict[str, str]:
        by_hash: dict[str, set[str]] = defaultdict(set)
        contaminated_hashes: set[str] = set()
        for draw in (self.log_data or {}).values():
            for (_, texture_hash), dhash in draw.get("texture_dhashes", {}).items():
                by_hash[texture_hash].add(dhash)

            contaminated_hashes.update(
                info["texture_hash"]
                for info in draw.get("textures", {}).values()
                if info["contamination"]
            )

        # A contaminated dump can retain its resource hash after its contents change.
        return {
            texture_hash: next(iter(values))
            for texture_hash, values in by_hash.items()
            if len(values) == 1 and texture_hash not in contaminated_hashes
        }

    def get_relevant_ids(self, target_hash: str, target_hash_type: BufferType) -> list[str]:
        if target_hash_type not in (BufferType.IB, BufferType.Draw_VB, BufferType.Blend_VB):
            raise ValueError(f"Unsupported draw resource type: {target_hash_type}")

        return list(self._draw_ids.get((target_hash_type, target_hash), ()))

    def set_relevant_ids(
        self, component: Component, component_hash: str, component_hash_type: BufferType
    ) -> None:
        component.ids = self.get_relevant_ids(component_hash, component_hash_type)
        logger.debug('Relevant IB IDs: {}'.format(component.ids))
        if len(component.ids) == 0:
            raise Exception("Invalid input hash {}".format(component_hash))

    def set_draw_data(self, component: Component):
        object_indices: list[int] = []
        object_indices_counts: list[int] = []
        ib_filepaths: list[Path] = []

        backup_position_paths: list[Path] = []
        backup_texcoord_paths: list[Path] = []
        backup_draw_vb2_paths: list[Path] = []

        for id in component.ids:
            vs_hash = self.get_vertex_shader_hash(id)
            ps_hash = self.get_pixel_shader_hash(id)
            ib_hash = self.get_ib_hash(id)

            ib_first_index = self.get_ib_first_index(id)
            ib_index_count = self.get_ib_index_count(id)

            if ib_first_index not in component.draw_data:
                component.draw_data[ib_first_index] = {id: ID_Data(vs_hash, ps_hash)}
                ib_filepath = self.compile_ib_filepath(id, ib_hash, vs_hash, ps_hash)
                if self.require_files and not ib_filepath.exists():
                    logger.error(
                        "ERROR: <PATH>%s</PATH> does not exist in the frame analysis folder.",
                        ib_filepath.name,
                    )
                    logger.warning(
                        "Your `analyse_options` [Hunting] 3dm key may be missing required values.",
                        extra={"TIMESTAMP": False},
                    )
                    raise BufferError()

                ib_filepaths.append(ib_filepath)
                object_indices.append(ib_first_index)
                object_indices_counts.append(ib_index_count)
            else:
                component.draw_data[ib_first_index][id] = ID_Data(vs_hash, ps_hash)

            if draw_hash := self.get_vb_hash(id, 0):
                backup_position_path = self.compile_vb_filepath(
                    id, draw_hash, 0, vs_hash, ps_hash
                )
                if backup_position_path.exists():
                    backup_position_paths.append(backup_position_path)

            if texcoord_hash := self.get_vb_hash(id, 1):
                backup_texcoord_path = self.compile_vb_filepath(
                    id, texcoord_hash, 1, vs_hash, ps_hash
                )
                if backup_texcoord_path.exists():
                    backup_texcoord_paths.append(backup_texcoord_path)

            if vb2_hash := self.get_vb_hash(id, 2):
                backup_draw_vb2_path = self.compile_vb_filepath(
                    id, vb2_hash, 2, vs_hash, ps_hash
                )
                if backup_draw_vb2_path.exists():
                    backup_draw_vb2_paths.append(backup_draw_vb2_path)

        component.backup_position_paths = backup_position_paths
        component.backup_texcoord_paths = backup_texcoord_paths
        component.backup_draw_vb2_paths = backup_draw_vb2_paths

        component.ib_paths = [
            ib_filepath
            for ib_filepath, _ in sorted(
                zip(ib_filepaths, object_indices), key=lambda item: item[1]
            )
        ]
        pairs = sorted(zip(object_indices, object_indices_counts), key=lambda p: p[0])
        first_sorted, counts_sorted = map(list, zip(*pairs))
        component.object_indices = first_sorted
        component.object_indices_counts = counts_sorted
        component.ib_hash = self.get_ib_hash(component.ids[0])
        component.draw_hash = self.get_vb_hash(component.ids[0], 0)
        component.texcoord_hash = self.get_vb_hash(component.ids[0], 1)
        component.draw_vb2_hash = self.get_vb_hash(component.ids[0], 2)

    def try_collect_indirect_cs_posing(self, component: Component):
        # The position buffer is copied to an intermediate buffer which is the target of
        # the CS posing and is afterward copied to a draw buffer to use in the index draw call.
        # e.g. Blade
        # 1. CopyResource: position_buffer -> draw_pose_buffer
        # 2. Apply Shapekeys on draw_pose_buffer
        # 3. Apply CS posing on draw_pose_buffer
        # 4. CopyResource: draw_pose_buffer -> draw_buffer
        root_id, draw_copy_path = self.traverse_copy_resource(component.draw_hash)
        if len(draw_copy_path) != 3:
            return False

        draw_pose_hash = draw_copy_path[1]
        position_hash  = draw_copy_path[2]

        pose_id = self.collect_pose_draw_call(component, draw_pose_hash)
        if not pose_id:
            return False

        self.collect_shapekey_data(component, pose_id, draw_pose_hash)

        component.root_cs_hash = self.get_compute_shader_hash(root_id)
        component.position_hash = position_hash
        component.pre_draw_hash = draw_pose_hash

        return True

    def traverse_copy_resource(self, start_hash):
        buffer_copy_path = [start_hash]
        root_id = None

        for ID in reversed(self.log_data):
            if "CopyResource" in self.log_data[ID]:
                for src_hash, dst_hash in reversed(self.log_data[ID]["CopyResource"]):
                    if buffer_copy_path[-1] == dst_hash:
                        # Skip if src == dst and its already captured
                        if buffer_copy_path[-1] == src_hash: continue
                        buffer_copy_path.append(src_hash)
                        root_id = ID

        return root_id, buffer_copy_path

    def collect_pose_draw_call(self, component: Component, pose_draw_hash: str):
        ID = [
            idx for idx in self.log_data
            if "CSSetUnorderedAccessViews" in self.log_data[idx]
            and pose_draw_hash in self.log_data[idx]["CSSetUnorderedAccessViews"].values()
            and "CSSetShaderResources" in self.log_data[idx]
            and pose_draw_hash in self.log_data[idx]["CSSetShaderResources"].values()
        ]
        if len(ID) == 0:
            return None

        ID = ID[0]

        pose_cs_hash = self.get_compute_shader_hash(ID)
        pose_draw_cst_slot = [
            s for s in self.log_data[ID]["CSSetShaderResources"]
            if pose_draw_hash == self.log_data[ID]["CSSetShaderResources"][s]
        ][0]
        draw_pose_path = self.compile_cs_t_filepath(ID, pose_draw_hash, pose_draw_cst_slot, pose_cs_hash, ext=".buf")
        component.position_path = draw_pose_path

        # Coping. Haven't found a reliable way to identify the blend slot without hard coding shader hashes
        # This is likely to fail in batched posing scenarios
        blend_cst_slot = "1"
        blend_hash = self.log_data[ID]["CSSetShaderResources"][blend_cst_slot]
        blend_path = self.compile_cs_t_filepath(ID, blend_hash, blend_cst_slot, pose_cs_hash, ext=".buf")
        component.blend_path = blend_path
        component.blend_hash = blend_hash

        return ID

    def collect_shapekey_data(self, component: Component, pose_id: str, pose_draw_hash: str):
        # iterate from pose_id to root_cs_id to collect all shapekey buffers
        for ID in reversed(self.log_data):
            if ID >= pose_id: continue
            if (
                    "CSSetUnorderedAccessViews" in self.log_data[ID]
                    and "CSSetShaderResources" in self.log_data[ID]
                    and self.log_data[ID]["CSSetUnorderedAccessViews"]["0"] == pose_draw_hash
            ):
                cs_hash = self.get_compute_shader_hash(ID)
                sk_buffer_hash = self.log_data[ID]["CSSetShaderResources"]["0"]
                sk_buffer_filename = self.compile_cs_t_filepath(ID, sk_buffer_hash, 0, cs_hash, ".buf")
                sk_buffer_path = self.frame_analysis_path / sk_buffer_filename
                component.shapekey_buffer_path = sk_buffer_path

                for slot, cb_hash in self.log_data[ID]["CSSetConstantBuffers"].items():
                    cb_filename_buf = self.compile_cs_cb_filepath(ID, cb_hash, slot, cs_hash, ".buf")
                    cb_filepath_buf = self.frame_analysis_path / cb_filename_buf
                    component.shapekey_cb_paths.append(cb_filepath_buf)

    def get_cs_pose_id(self, component: Component):
        if not component.draw_vb2_hash:
            return None

        # Unposed position data may be initialized by some cs long before the posing draw call.
        root_cs_ids = sorted([
            id
            for id in self.log_data
            if "CSSetUnorderedAccessViews" in self.log_data[id]
            and component.draw_hash
            in self.log_data[id]["CSSetUnorderedAccessViews"].values()
        ])
        if len(root_cs_ids) == 0:
            return None

        pose_ids = [
            id
            for id in root_cs_ids
            if "CSSetShaderResources" in self.log_data[id]
            and component.draw_vb2_hash
            in self.log_data[id]["CSSetShaderResources"].values()
        ]
        if len(pose_ids) == 0:
            return None

        return root_cs_ids[0], pose_ids[0]

    def set_cs_prepose_data(self, component: Component, root_cs_id: str, pose_id: str):
        root_cs_hash = self.get_compute_shader_hash(root_cs_id)
        pose_cs_hash = self.get_compute_shader_hash(pose_id)

        if "CopyResource" in self.log_data[root_cs_id] and (
            src_uav_hashes := [
                src_hash
                for src_hash, dst_hash in self.log_data[root_cs_id]["CopyResource"]
                if dst_hash == component.draw_hash
            ]
        ):
            position_slot = "0"
            position_hash = src_uav_hashes[0]
            position_path = self.compile_cs_u_filepath(
                root_cs_id, component.draw_hash, position_slot, root_cs_hash, ext=".buf"
            )

            cst0_hash = self.log_data[root_cs_id]["CSSetShaderResources"]["0"]
            cst0_filename = self.compile_cs_t_filepath(
                root_cs_id, cst0_hash, 0, root_cs_hash, ".buf"
            )

            component.shapekey_buffer_path = self.frame_analysis_path / cst0_filename
            for slot, cb_hash in self.log_data[root_cs_id][
                "CSSetConstantBuffers"
            ].items():
                cb_filename_buf = self.compile_cs_cb_filepath(
                    root_cs_id, cb_hash, slot, root_cs_hash, ".buf"
                )
                cb_filepath_buf = self.frame_analysis_path / cb_filename_buf
                component.shapekey_cb_paths.append(cb_filepath_buf)

        else:
            position_slot = [
                slot
                for slot in self.log_data[root_cs_id][
                    "CSSetUnorderedAccessViews"
                ].keys()
                if self.log_data[root_cs_id]["CSSetUnorderedAccessViews"][slot]
                == component.draw_hash
            ][0]
            position_hash = self.log_data[root_cs_id]["CSSetShaderResources"][
                position_slot
            ]
            position_path = self.compile_cs_t_filepath(
                root_cs_id, position_hash, position_slot, root_cs_hash, ext=".buf"
            )

        blend_slot = [
            slot
            for slot in self.log_data[pose_id]["CSSetShaderResources"].keys()
            if self.log_data[pose_id]["CSSetShaderResources"][slot]
            == component.draw_vb2_hash
        ][0]
        blend_hash = self.log_data[pose_id]["CSSetShaderResources"][blend_slot]
        blend_path = self.compile_cs_t_filepath(
            pose_id, blend_hash, blend_slot, pose_cs_hash, ext=".buf"
        )

        component.root_cs_hash = root_cs_hash
        component.pose_cs_hash = pose_cs_hash

        component.position_hash = position_hash
        component.position_path = position_path

        component.blend_hash = blend_hash
        component.blend_path = blend_path

    def get_pose_id(self, component: Component):
        if not component.draw_hash:
            return None

        pose_ids = [
            id
            for id in self.log_data
            if "SOSetTargets" in self.log_data[id]
            and "0" in self.log_data[id]["SOSetTargets"]
            and self.log_data[id]["SOSetTargets"]["0"] == component.draw_hash
        ]
        if len(pose_ids) == 0:
            return None
        if len(pose_ids) == 1:
            return pose_ids[0]

        if len(pose_ids) > 1:
            # Draw hash may be shared.
            # Pick the pose_id with the matching texcoord_hash as well
            # TODO: Only handling hsr/zzz case currently. Investigate further later
            prepose_buffer_count = len(self.log_data[pose_ids[0]]["IASetVertexBuffers"])
            if prepose_buffer_count == 3:
                pose_ids = [
                    id
                    for id in pose_ids
                    if self.log_data[id]["IASetVertexBuffers"]["1"]
                    == component.texcoord_hash
                ]

        # Yunli weapon is posed twice for some reason?
        return pose_ids[0]

    def set_prepose_data(self, component: Component, pose_id: str):
        vs_hash = self.get_vertex_shader_hash(pose_id)
        assert "IASetVertexBuffers" in self.log_data[pose_id]

        prepose_buffer_count = len(self.log_data[pose_id]["IASetVertexBuffers"])
        if prepose_buffer_count == 2:
            prepose_data = (["0", "1"], [BufferType.Position_VB, BufferType.Blend_VB])
        elif prepose_buffer_count == 3:
            prepose_data = (
                ["0", "1", "2"],
                [BufferType.Position_VB, BufferType.Texcoord_VB, BufferType.Blend_VB],
            )
        else:
            raise Exception()

        for slot, buffer_type in zip(*prepose_data):
            buffer_hash = self.log_data[pose_id]["IASetVertexBuffers"][slot]
            buffer_path = self.compile_vb_filepath(
                pose_id, buffer_hash, slot, vs_hash, ext=".txt"
            )

            if buffer_type == BufferType.Position_VB:
                component.root_vs_hash = vs_hash
                component.position_hash = buffer_hash
                component.position_path = buffer_path
            elif buffer_type == BufferType.Texcoord_VB:
                component.texcoord_hash = buffer_hash
                component.texcoord_path = buffer_path
            elif buffer_type == BufferType.Blend_VB:
                component.blend_hash = buffer_hash
                component.blend_path = buffer_path

    def set_shapekey_data(self, component: Component, pose_id: str):
        """
        Must be called after `set_prepose_data` since the position hash is used as a safeguard
        """
        if "CopyResource" not in self.log_data[pose_id]:
            return

        # There may be multiple CopyResource calls in the same draw call.
        # Though its very unlikely for the Pose draw call to be like so,
        # this is still a good safeguard to have.
        # We are only interested in the CopyResource that copies the UAV
        # data (source) into the pose call Position buffer (destination)
        src_uav_hashes = [
            src_hash
            for src_hash, dst_hash in self.log_data[pose_id]["CopyResource"]
            if dst_hash == component.position_hash
        ]

        if len(src_uav_hashes) == 0:
            return

        # Pick the last one to account for a possible(?) edge case
        #   CopyResource(src=aaa, dst=123)
        #   CopyResource(src=bbb, dst=123)
        #   CopyResource(src=ccc, dst=123)
        src_uav_hash = src_uav_hashes[-1]

        shapekey_ids = [
            id
            for id in self.log_data
            if "CSSetUnorderedAccessViews" in self.log_data[id]
            and "0" in self.log_data[id]["CSSetUnorderedAccessViews"]
            and self.log_data[id]["CSSetUnorderedAccessViews"]["0"] == src_uav_hash
        ]

        cs_hash = self.get_compute_shader_hash(shapekey_ids[0])
        cst0_hash = self.log_data[shapekey_ids[0]]["CSSetShaderResources"]["0"]
        cst0_filename = self.compile_cs_t_filepath(
            shapekey_ids[0], cst0_hash, 0, cs_hash, ".buf"
        )

        for shapekey_id in shapekey_ids:
            assert "CSSetConstantBuffers" in self.log_data[shapekey_id]
            assert cs_hash == self.get_compute_shader_hash(shapekey_id)

            for slot, cb_hash in self.log_data[shapekey_id][
                "CSSetConstantBuffers"
            ].items():
                cb_filename_buf = self.compile_cs_cb_filepath(
                    shapekey_id, cb_hash, slot, cs_hash, ".buf"
                )
                cb_filepath_buf = self.frame_analysis_path / cb_filename_buf

                # Default marking_actions at the time of writing does NOT include `dump_cb`
                # If constant buffers are indeed missing, warn the user and give up on
                # shapekeys for this extraction
                if self.require_files and not cb_filepath_buf.exists():
                    logger.warning(
                        "<PATH>%s</PATH> does not exist. Discovered shapekey data cannot be extracted!",
                        cb_filepath_buf.name,
                    )
                    component.shapekey_cb_paths = []
                    return

                component.shapekey_cb_paths.append(cb_filepath_buf)

        component.cs_hash = cs_hash
        component.uav_hash = src_uav_hash
        component.shapekey_buffer_hash = cst0_hash
        component.shapekey_buffer_path = self.frame_analysis_path / cst0_filename

    def set_textures_id(self, component: Component, game="zzz"):
        """
        Guess the Draw ID with the most useful texture data
        so that the texture picker would initially load the
        textures from it instead of loading the textures of
        a Draw ID that has likely misleading texture data.

        GI: First Draw ID above 000010
        Others: Draw ID with the most textures that are not bleed,
        among those with render target o0 if there are any

        Note that this its not guaranteed that the Draw ID
        chosen will be the best. Dumping render targets is
        optional as well...
        """
        for first_index, draw_ids in component.draw_data.items():
            if game == "gi":
                component.tex_index_id[first_index] = next(
                    (draw_id for draw_id in draw_ids if int(draw_id) >= 15),
                    next(iter(draw_ids)),
                )
                continue

            color_draw_ids = [draw_id for draw_id in draw_ids if self._has_color_target(draw_id)]
            component.tex_index_id[first_index] = max(
                color_draw_ids or draw_ids, key=self._count_used_texture_slots
            )

    def _has_color_target(self, draw_id: str) -> bool:
        render_targets = self.log_data[draw_id].get("render_targets", {})
        return any(rt["slot"] == "0" for rt in render_targets.values())

    def _count_used_texture_slots(self, draw_id: str) -> int:
        candidates = self._texture_candidates(draw_id)
        return len({
            int(info["texture_slot"]) for info in candidates.values() if not info["bleed"]
        })

    def _texture_candidates(self, draw_id: str) -> dict[Path, dict]:
        draw = self.log_data[draw_id]
        candidates = {
            Path(path): info for path, info in draw.get("textures", {}).items()
            if os.path.isfile(path)
        }

        # Some dumps omit texture lines or encode filenames incorrectly.
        return candidates or {
            path: info
            for path, info in self._textures_from_directory(draw_id, draw).items()
            if os.path.isfile(path)
        }

    def _count_missing_textures(self, draw_id: str, found_slots: set[int]) -> int:
        draw = self.log_data[draw_id]
        listed = draw.get("textures") or self._textures_from_directory(draw_id, draw)

        return len({int(info["texture_slot"]) for info in listed.values()} - found_slots)

    def collect_textures(self, component: Component) -> None:
        for draws in component.draw_data.values():
            for draw_id, data in draws.items():
                by_slot = {}
                for path, info in self._texture_candidates(draw_id).items():
                    slot = int(info["texture_slot"])
                    previous = by_slot.get(slot)
                    if previous is not None:
                        _, previous_info = previous
                        if previous_info["texture_hash"] != info["texture_hash"]:
                            logger.warning(
                                "Skipping texture with hash %s at slot %s colliding with %s.",
                                info["texture_hash"], slot, previous_info["texture_hash"],
                            )
                            continue
                        if info["extension"] != "dds":
                            continue

                    by_slot[slot] = (path, info)

                self.missing_texture_count += self._count_missing_textures(draw_id, set(by_slot))

                dhashes = self.log_data[draw_id].get("texture_dhashes", {})
                data.textures = [
                    self._make_texture(*by_slot[slot], dhashes=dhashes)
                    for slot in sorted(by_slot)
                ]

    def _make_texture(
        self, path: Path, info: dict, *, dhashes: dict[tuple[int, str], str]
    ) -> Texture:
        texture_hash = info["texture_hash"].lower()
        key = (int(info["texture_slot"]), texture_hash)
        dhash = dhashes.get(key)
        if dhash is None and not info["contamination"]:
            dhash = self._texture_dhashes.get(texture_hash)

        return Texture(path, source=self._texture_source(path), dhash=dhash, **info)

    def _texture_source(self, path: Path) -> TextureSource:
        # The dumps of one texture are links to one file, so draws share its metadata.
        # Some file systems report no file ID.
        try:
            stat = path.stat()
        except OSError:
            # The file vanished after it was listed: its metadata reads as unknown.
            return TextureSource(path)

        key = (stat.st_dev, stat.st_ino) if stat.st_ino else path

        return self._texture_sources.setdefault(key, TextureSource(path))

    def _textures_from_directory(self, draw_id: str, draw: dict) -> dict[Path, dict]:
        if self._directory_textures is None:
            index = defaultdict(list)
            for path in self.frame_analysis_path.iterdir():
                if path.suffix.lower() in (".dds", ".jpg"):
                    if match := DIR_TEXTURE_PATTERN.match(path.name):
                        index[match[1]].append((path, match))
            self._directory_textures = index

        return {
            path: {
                "texture_slot": match[2],
                "texture_hash": match[4],
                "contamination": match[3][:-1] if match[3] else "",
                "extension": path.suffix[1:].lower(),
                "bleed": is_texture_bleed(draw, match[2], match[4]),
            }
            for path, match in self._directory_textures.get(draw_id, [])
        }

    def check_analysis(self, component: Component):

        # Check required .txt and .buf files exist in frame analysis folder
        txt_paths: dict[str, Path] = {
            "Position Data": component.position_path,
            "Blend Data": component.blend_path,
            "Texcoord Data": component.texcoord_path,
            "Backup Position Data": component.backup_position_paths[0]
            if component.backup_position_paths
            else None,
            "Backup Texcoord Data": component.backup_texcoord_paths[0]
            if component.backup_texcoord_paths
            else None,
        }
        for k, txt_path in txt_paths.items():
            if not txt_path:
                continue

            buf_path = txt_path.with_suffix(".buf")

            missing_path: Path = None
            if not txt_path.exists():
                missing_path = txt_path
            if not buf_path.exists():
                missing_path = buf_path
            if missing_path:
                logger.error(
                    "%s: <PATH>%s</PATH> does not exist in the frame analysis folder.",
                    k,
                    missing_path.name,
                )
                logger.warning(
                    "Make sure to include `buf` in addition to `txt` in your `analyse_options` [Hunting] 3dm key.",
                    extra={"TIMESTAMP": False},
                )
                logger.warning(
                    "If you're performing targeted dumps, also check your targeted .ini is correctly targeting the model.",
                    extra={"TIMESTAMP": False},
                )
                raise BufferError()

        return

    def compile_vb_filepath(
        self, draw_id, vb_hash, slot, vs_hash, ps_hash=None, ext=".txt"
    ):
        resources = [(f"vb{slot}", vb_hash), ("vs", vs_hash)]
        if ps_hash:
            resources.append(("ps", ps_hash))
        return self.compile_filepath(draw_id, resources, ext)

    def compile_ib_filepath(self, draw_id, ib_hash, vs_hash, ps_hash, ext=".txt"):
        resources = [(f"ib", ib_hash), ("vs", vs_hash)]
        if ps_hash:
            resources.append(("ps", ps_hash))
        return self.compile_filepath(draw_id, resources, ext)

    def compile_cs_t_filepath(self, draw_id, texture_hash, slot, cs_hash, ext=".txt"):
        resources = [(f"cs-t{slot}", texture_hash), ("cs", cs_hash)]
        return self.compile_filepath(draw_id, resources, ext)

    def compile_cs_u_filepath(self, draw_id, uav_hash, slot, cs_hash, ext=".txt"):
        resources = [(f"u{slot}", uav_hash), ("cs", cs_hash)]
        return self.compile_filepath(draw_id, resources, ext)

    def compile_cs_cb_filepath(self, draw_id, cb_hash, slot, cs_hash, ext=".txt"):
        resources = [(f"cs-cb{slot}", cb_hash), ("cs", cs_hash)]
        return self.compile_filepath(draw_id, resources, ext)

    def compile_filepath(self, draw_id, resources: list[tuple[str, str]], ext=".txt"):
        filename = "{}-{}{}".format(
            draw_id,
            "-".join([
                f"{resource}={resource_hash}" for resource, resource_hash in resources
            ]),
            ext,
        )

        return Path(self.frame_analysis_path, filename)

    def get_prev_draw_id(self, draw_id: str) -> str:
        draw_number = int(draw_id)
        if draw_number == 1:
            raise Exception()
        return str(draw_number - 1).zfill(6)

    def get_compute_shader_hash(self, draw_id: str) -> str:
        return self._get_shader_hash(draw_id, "CSSetShader")

    def get_vertex_shader_hash(self, draw_id: str) -> str:
        return self._get_shader_hash(draw_id, "VSSetShader")

    def get_pixel_shader_hash(self, draw_id: str) -> str:
        return self._get_shader_hash(draw_id, "PSSetShader")

    def _get_shader_hash(self, draw_id: str, shader_command: str) -> str:
        visited = []
        while (draw_id, shader_command) not in self._shader_hashes:
            draw = self.log_data[draw_id]
            visited.append(draw_id)
            if shader_command in draw:
                self._shader_hashes[draw_id, shader_command] = draw[shader_command]
                break
            draw_id = self.get_prev_draw_id(draw_id)

        shader_hash = self._shader_hashes[draw_id, shader_command]
        for previous_id in visited:
            self._shader_hashes[previous_id, shader_command] = shader_hash
        return shader_hash

    def get_vb_hash(self, draw_id: str, slot: int):
        if (
            "IASetVertexBuffers" in self.log_data[draw_id]
            and str(slot) in self.log_data[draw_id]["IASetVertexBuffers"]
        ):
            return self.log_data[draw_id]["IASetVertexBuffers"][str(slot)]
        return ""

    def get_ib_hash(self, draw_id: str):
        return self.log_data[draw_id]["IASetIndexBuffer"]

    def get_ib_index_count(self, draw_id: str) -> int:
        if "DrawIndexedInstanced" in self.log_data[draw_id]:
            return int(
                self.log_data[draw_id]["DrawIndexedInstanced"]["IndexCountPerInstance"]
            )
        elif "DrawIndexed" in self.log_data[draw_id]:
            return int(self.log_data[draw_id]["DrawIndexed"]["IndexCount"])
        else:
            print(self.log_data[draw_id])
            raise Exception()

    def get_ib_first_index(self, draw_id: str) -> int:
        if "DrawIndexedInstanced" in self.log_data[draw_id]:
            return int(
                self.log_data[draw_id]["DrawIndexedInstanced"]["StartIndexLocation"]
            )
        elif "DrawIndexed" in self.log_data[draw_id]:
            return int(self.log_data[draw_id]["DrawIndexed"]["StartIndexLocation"])
        else:
            print(self.log_data[draw_id])
            raise Exception()


LOG_TEXTURE_PATTERN = re.compile(
    r"""
    ^
    \d{6}\ 3DMigoto\ Dumping\ Texture2D\ .*?FrameAnalysis-.*?\\
    (?P<texture_filename>\d{6}-(?P<resource_prefix>ps-t|o)(?P<texture_slot>\d+)=(?P<contamination>!.!=)?(?P<texture_hash>[a-f0-9]{8}).*?\.(?P<extension>.{3}))
    \ ->\ .*\\[a-f0-9]{8}-(?P<texture_format>.*)\..{3}
    $
    """,
    flags=re.VERBOSE,
)


RESOURCE_DHASH_PATTERN = re.compile(r"\bdhash=([a-f0-9]{16})(?=\s|$)", re.IGNORECASE)


def _parse_resource_binding(draw: dict, command: str, slot: str, fields: str) -> None:
    if command != "PSSetShaderResources":
        draw[command][slot] = fields
        return

    parts = fields.split(maxsplit=1)
    texture_hash = parts[0].lower() if parts else ""
    draw[command][slot] = texture_hash
    if texture_hash and slot.isdecimal() and len(parts) > 1:
        if match := RESOURCE_DHASH_PATTERN.search(parts[1]):
            key = (int(slot), texture_hash)
            draw.setdefault("texture_dhashes", {})[key] = match[1].lower()


def _pixel_shader_state(draw: dict) -> dict:
    # Later draws inherit it even when the rest of the block is discarded.
    state_keys = ("PSSetShader", "null_pixel_shader", "PSSetShaderResources")
    return {k: draw[k] for k in state_keys if k in draw}


def parse_frame_analysis_log_file(log_path: Path):
    started_at = time.monotonic()
    for encoding in ("utf-8", "cp1252"):
        try:
            log_data = _parse_log(log_path, encoding)
            logger.info(
                "Read %s/%s in %.3fs", log_path.parent.name, log_path.name,
                time.monotonic() - started_at,
            )
            return log_data
        except UnicodeDecodeError:
            continue

    logger.error("Malformed log.txt. Failed to decode log file using UTF-8 or cp1252")
    return None


LOG_DRAW_ID_PATTERN = re.compile(r"\d{6}")
LOG_BINDING_PATTERN = re.compile(r"^\s*(.*):(?: view=0x.*?)? resource=.*? hash=(.*)$")
# XXMI writes no hash for an unknown resource, but the call goes on with the next slot.
LOG_TEXTURE_BINDING_PATTERN = re.compile(
    r"^\s*(.*):(?: view=0x.*?)? resource=\S*(?: hash=(.*))?"
)
LOG_HASH_PATTERN = re.compile(r"hash=([a-f0-9]+)")
LOG_NULL_PIXEL_SHADER_PATTERN = re.compile(r"\bpPixelShader:0x0+,")
LOG_DRAW_ARGUMENT_PATTERN = re.compile(r"\b([a-z]+):(.+?\b)", re.IGNORECASE)


def _parse_log(log_path: Path, encoding: str):
    log_data = {}
    with open(log_path, "r", encoding=encoding) as log_file:
        log_file.readline()  # skip first line

        # A binding block ends at the first line that is not a binding:
        # that line is already read, so it is carried into the next iteration.
        lookahead = ""
        while line := lookahead or log_file.readline():
            lookahead = ""

            if m := LOG_DRAW_ID_PATTERN.match(line):
                draw_id = m.group()
                if draw_id not in log_data:
                    log_data[draw_id] = {}

                    # Bleed some hashes into the previous ID
                    # The data of the previous draw call has been fully captured
                    # However, the game can bleed resources if they are used in consecutive draw calls instead
                    # of re-assigning. This happens with the hsr log in screen train, the ib hash bleeds through
                    # draw calls intentionally.
                    # TODO this "bleed reconcilation" isnt called for the last draw call but I dont want to bother now
                    if int(draw_id) > 1:
                        prev_draw_id = "{:06}".format(int(draw_id) - 1)
                        prev_prev_draw_id = "{:06}".format(int(draw_id) - 2)
                        try:
                            if (
                                "DrawIndexedInstanced" in log_data[prev_draw_id]
                                or "DrawIndexed" in log_data[prev_draw_id]
                            ) and "IASetIndexBuffer" not in log_data[prev_draw_id]:
                                log_data[prev_draw_id]["IASetIndexBuffer"] = log_data[
                                    prev_prev_draw_id
                                ]["IASetIndexBuffer"]
                        except:
                            # nop not handling this for the 1 in a thousand that a draw call is supposed to have an
                            # ib hash but the previous draw doesnt either. This shouldnt happen but just in case it
                            # ever does, pretend you saw nothing
                            pass

                if line[7:15] == "3DMigoto":
                    if m := LOG_TEXTURE_PATTERN.match(line):
                        filepath = Path(
                            log_path.parent, m.group("texture_filename")
                        ).absolute()
                        if m.group("resource_prefix") == "ps-t":
                            if "textures" not in log_data[draw_id]:
                                log_data[draw_id]["textures"] = {}
                            log_data[draw_id]["textures"][str(filepath)] = {
                                "texture_slot": m.group("texture_slot"),
                                "texture_hash": m.group("texture_hash"),
                                "texture_format": m.group("texture_format"),
                                "contamination": m.group("contamination")[:-1]
                                if m.group("contamination")
                                else "",
                                "extension": m.group("extension"),
                            }
                        else:
                            if "render_targets" not in log_data[draw_id]:
                                log_data[draw_id]["render_targets"] = {}
                            log_data[draw_id]["render_targets"][str(filepath)] = {
                                "slot": m.group("texture_slot")
                            }

                    continue

                keyword = line[7:].split("(", maxsplit=1)[0]
                if keyword in [
                    "IASetVertexBuffers",
                    "SOSetTargets",
                    "CSSetUnorderedAccessViews",
                    "CSSetShaderResources",
                    "CSSetConstantBuffers",
                    "PSSetShaderResources",
                ]:
                    if keyword not in log_data[draw_id]:
                        log_data[draw_id][keyword] = {}

                    pattern = (
                        LOG_TEXTURE_BINDING_PATTERN
                        if keyword == "PSSetShaderResources"
                        else LOG_BINDING_PATTERN
                    )
                    line = log_file.readline()
                    while s := pattern.match(line):
                        slot, fields = s.groups(default="")
                        _parse_resource_binding(log_data[draw_id], keyword, slot, fields)
                        line = log_file.readline()
                    lookahead = line

                elif keyword in ["CopyResource"]:
                    # CopyResource could be called multiple times in the same call with distinct key pairs (src, dst)
                    if keyword not in log_data[draw_id]:
                        log_data[draw_id][keyword] = []

                    src_hash = log_file.readline().strip().split("hash=")[1]
                    dst_hash = log_file.readline().strip().split("hash=")[1]
                    log_data[draw_id][keyword].append((src_hash, dst_hash))

                elif keyword in [
                    "IASetIndexBuffer",
                    "PSSetShader",
                    "VSSetShader",
                    "CSSetShader",
                ]:
                    if keyword == "PSSetShader":
                        # A separate flag: file names still need the hash of the last shader.
                        log_data[draw_id]["null_pixel_shader"] = bool(
                            LOG_NULL_PIXEL_SHADER_PATTERN.search(line)
                        )

                    hash_match = LOG_HASH_PATTERN.search(line)
                    if not hash_match:
                        continue
                    # assert(keyword not in log_data[draw_id])
                    log_data[draw_id][keyword] = hash_match.group(1)

                elif keyword in ["DrawIndexedInstanced", "DrawIndexed"]:
                    args = LOG_DRAW_ARGUMENT_PATTERN.findall(
                        line.split("(")[1].split(")")[0]
                    )
                    assert keyword not in log_data[draw_id]
                    log_data[draw_id][keyword] = {arg[0]: arg[1] for arg in args}

                elif keyword in ["DrawIndexedInstancedIndirect"]:
                    log_data[draw_id] = _pixel_shader_state(log_data[draw_id])

                elif keyword in ["ClearRenderTargetView"]:
                    log_data[draw_id] = _pixel_shader_state(log_data[draw_id])

            else:
                continue

    mark_texture_bleed(log_data)
    return log_data
