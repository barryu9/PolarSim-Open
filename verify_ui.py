"""Drive the current web UI, including the v1.8 browser regression suite."""
from polar_sim import __version__
from verify_ui_v180 import main

if __name__ == '__main__':
    main('v'+__version__.replace('.',''))
