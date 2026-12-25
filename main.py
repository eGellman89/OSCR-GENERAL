from argparse import ArgumentParser
from multiprocessing import freeze_support, set_start_method, get_start_method
import os
import sys

from OSCRUI import OSCRUI


class Launcher():

    __version__ = '11.1.2+general.1'

    @staticmethod
    def base_path() -> str:
        """initialize the base path"""
        try:
            base_path = sys._MEIPASS
        except Exception:
            if getattr(sys, 'frozen', False):
                # The application is frozen
                base_path = os.path.dirname(sys.executable)
            else:
                base_path = os.path.abspath(os.path.dirname(__file__))
        return base_path

    @staticmethod
    def launch():
        argparser = ArgumentParser(prog='oscr-general', description='OSCR General')
        argparser.add_argument(
            '--config_dir', type=str, required=False,
            help='Change configuration directory (must be readable and writable)')
        args, _ = argparser.parse_known_args()
        exit_code = OSCRUI(
            args=args, app_dir_path=Launcher.base_path(), version=Launcher.__version__).run()
        sys.exit(exit_code)


def launch():
    freeze_support()
    try:
        set_start_method('spawn')
    except RuntimeError:
        if get_start_method() != 'spawn':
            set_start_method('spawn', force=True)
    Launcher.launch()


if __name__ == '__main__':
    launch()
