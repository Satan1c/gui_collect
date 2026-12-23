import os
import logging
import json
import shutil
from dataclasses import asdict
from typing import Callable

from gui_collect.backend.config.structs import ConfigData
from gui_collect.backend.config.exceptions import InvalidConfigData


logger = logging.getLogger(__name__)


class Config:
    __instance = None

    def __init__(self, config_directory: str = "."):
        if Config.__instance != None:
            raise Exception("Config already created.")
        Config.__instance = self

        print("Initializing Config")

        self.temp_data = {}
        self._config_directory = config_directory
        self._config_filename = "config.json"
        self._config_filepath = os.path.join(config_directory, self._config_filename)
        # Set when the original could not be backed up, so that it must survive the session.
        self.save_block_message = ""

        if not self._check_config_exists():
            self._create_config()
            print("\t- Created config at", self._config_filepath)
        else:
            print("\t- Reading config from", self._config_filepath)

        self._load_config()
        print("\t- Loaded")

        self.config_key_callbacks: dict[str, list[Callable]] = {}
        # Called after each change. The app replaces it to merge the saves of quick edits.
        self.request_save: Callable[[], None] = self.save_config

    def set_config_key_value(
        self, key_path: list[str], value, is_path=False, echo=True
    ):
        d = self.data
        for i, key in enumerate(key_path):
            if i == len(key_path) - 1:
                if type(d) is dict:
                    d[key] = value
                else:
                    d.__setattr__(key, value)

            if type(d) is dict:
                d = d[key]
            else:
                d = d.__getattribute__(key)

        self.request_save()
        self.trigger_callbacks(key_path, value)

        if echo:
            if is_path:
                value = "<PATH>{}</PATH>".format(value)
            logger.info("Set Config: {} = {}".format("/" + "/".join(key_path), value))

    def trigger_callbacks(self, key_path: list[str], value, skip_callback=None):
        key_path = "/" + "/".join(key_path)
        if key_path in self.config_key_callbacks:
            for callback in self.config_key_callbacks[key_path]:
                if skip_callback == callback:
                    continue
                callback(value)

    def get_config_key_value(self, key_path: list[str]):
        d = self.data
        for key in key_path:
            if type(d) is dict:
                d = d[key]
            else:
                d = d.__getattribute__(key)
        return d

    def register_config_update_handler(self, key_path: list[str], callback: Callable):
        key_path = "/" + "/".join(key_path)
        if key_path not in self.config_key_callbacks:
            self.config_key_callbacks[key_path] = []
        self.config_key_callbacks[key_path].append(callback)

    def deregister_config_update_handler(self, key_path: list[str]):
        key_path = "/" + "/".join(key_path)
        if key_path in self.config_key_callbacks:
            self.config_key_callbacks.pop(key_path)

    @staticmethod
    def get_instance():
        if Config.__instance == None:
            raise Exception("Config haven't been initialized.")
        return Config.__instance

    def _check_config_exists(self):
        files = os.listdir(self._config_directory)
        return self._config_filename in files

    def _create_config(self):
        self._write_config(ConfigData())

    def _load_config(self) -> dict:
        with open(self._config_filepath, "r", encoding="utf-8") as f:
            try:
                d = json.load(f)
                ConfigData.validate_config_data(d)
                self.data = ConfigData(**d)
                if self.data.has_dropped_preset_data():
                    self._back_up_config("config.invalid-presets.json")
                if self.data.has_converted_presets():
                    # Only the first copy is certain to be from before the conversion.
                    self._back_up_config(
                        "config.before-texture-specs.json", keep_existing=True
                    )
            except json.decoder.JSONDecodeError:
                print(
                    "\tconfig: JSON Decode Error. config.json is not a valid json file."
                )
                self.prompt_config_refresh()
            except InvalidConfigData:
                pass

    def _back_up_config(self, filename: str, keep_existing: bool = False) -> None:
        backup_path = os.path.join(self._config_directory, filename)
        if keep_existing and os.path.lexists(backup_path):
            print("\t- Kept the existing backup at", backup_path)
            return

        # Copied aside first: a cut off copy must not pass for a backup in a later session.
        partial_path = backup_path + ".partial"
        try:
            shutil.copyfile(self._config_filepath, partial_path)
            os.replace(partial_path, backup_path)
        except OSError as error:
            self.save_block_message = (
                "Settings of this session will not be saved. "
                f"Could not back up the original config to {backup_path}: {error}"
            )
            logger.error(self.save_block_message)
            return

        print("\t- Saved the original config to", backup_path)

    def save_config(self):
        if self.save_block_message:
            logger.error(
                "Settings were not saved: %s has no backup", self._config_filepath
            )
            return

        self._write_config(self.data)

    def _write_config(self, data: ConfigData) -> None:
        # Resolved first: replacing a symlink would leave its target outdated.
        path = os.path.realpath(self._config_filepath)

        # Written aside first: a cut off write must not destroy the config.
        partial_path = path + ".partial"
        with open(partial_path, "w", encoding="utf-8") as f:
            json.dump(asdict(data), f, indent=4)
        os.replace(partial_path, path)

    def prompt_config_refresh(self):
        ans = ""
        while ans not in ["y", "n"]:
            ans = input("\tOverwrite config.json with default config? (y/n): ").lower()

        if ans == "y":
            self._create_config()
            return self._load_config()
        else:
            exit("\tInvalid config.json. Exiting.")
