"""Optional source build. The Windows release already includes this binary."""
import os
import numpy as np
from setuptools import Extension, setup

setup(name='polar-simulation-manager-native', version='1.0.0', ext_modules=[Extension(
    'polar_sim._scl_extended_cpp', sources=['polar_sim/native/scl_extended_cpp.cpp'],
    depends=['polar_sim/native/scl_step_decoder_cpp.cpp'], include_dirs=[np.get_include()],
    language='c++', extra_compile_args=['/O2','/std:c++17','/fp:strict'] if os.name=='nt'
                                     else ['-O3','-std=c++17','-ffp-contract=off'])])
