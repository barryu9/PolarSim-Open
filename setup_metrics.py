"""New statistics kernel; legacy FER DLLs remain byte-for-byte unchanged."""
import os
import numpy as np
from setuptools import Extension,setup
setup(name='polar-simulation-manager-metrics',version='1.1.0',ext_modules=[Extension(
    'polar_sim._scl_metrics_cpp',sources=['polar_sim/native/scl_metrics_cpp.cpp'],
    depends=['polar_sim/native/scl_step_decoder_cpp.cpp'],include_dirs=[np.get_include()],language='c++',
    extra_compile_args=['/O2','/std:c++17','/fp:strict'] if os.name=='nt' else ['-O3','-std=c++17','-ffp-contract=off'])])
