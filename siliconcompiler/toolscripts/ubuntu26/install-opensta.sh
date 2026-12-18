#!/bin/bash

set -ex

# Get directory of script
src_path=$(cd -- "$(dirname "$0")" >/dev/null 2>&1 ; pwd -P)/..

# Install prerequisites only when they are missing
. "${src_path}/_prereqs.sh"

install_prereqs git build-essential wget
install_prereqs tcl-dev tcl-tclreadline \
    bison flex libfl-dev zlib1g-dev automake autotools-dev

mkdir -p deps
cd deps

python3 -m venv .opensta --clear
. .opensta/bin/activate
python3 -m pip install cmake==3.31.6

USE_SUDO_INSTALL="${USE_SUDO_INSTALL:-yes}"
if [ "${USE_SUDO_INSTALL:-yes}" = "yes" ]; then
    SUDO_INSTALL="sudo -E PATH=$PATH"
else
    SUDO_INSTALL=""
fi

if [ ! -z ${PREFIX} ]; then
    cmake_args="-DCMAKE_INSTALL_PREFIX=$PREFIX"
    config_prefix="--prefix=$PREFIX"
    export PATH="$PREFIX/bin:$PATH"
fi

# eigen
mkdir -p eigen3
cd eigen3
git clone --depth=1 -b 3.4 https://gitlab.com/libeigen/eigen.git
cd eigen
mkdir build
cd build
cmake $cmake_args ..
make -j${NPROC:-$(nproc)}
$SUDO_INSTALL make install

cd ../../..
# cudd
mkdir -p cudd
cd cudd
git clone --depth=1 -b 3.0.0 https://github.com/The-OpenROAD-Project/cudd.git
cd cudd
autoreconf
./configure $config_prefix
make -j${NPROC:-$(nproc)}
$SUDO_INSTALL make install

cd ../..
#swig
wget -O swig.tar.gz https://github.com/swig/swig/archive/v4.1.0.tar.gz
tar xfz swig.tar.gz
cd swig-4.1.0

wget https://github.com/PCRE2Project/pcre2/releases/download/pcre2-10.42/pcre2-10.42.tar.gz
./Tools/pcre-build.sh

./autogen.sh
./configure $config_prefix
make -j${NPROC:-$(nproc)}
$SUDO_INSTALL make -j${NPROC:-$(nproc)} install

cd ../..
# opensta
git clone $(python3 ${src_path}/_tools.py --tool opensta --field git-url) opensta
cd opensta
git checkout $(python3 ${src_path}/_tools.py --tool opensta --field git-commit)
git submodule update --init --recursive

mkdir -p build
cd build
# tcl-tclreadline 2.4.x (Ubuntu 26) moved its shared libs out of the default
# linker path into the Tcl package dir, so OpenSTA's find_library() misses them
# at build time and ld.so misses them at run time. Point CMake at wherever dpkg
# actually installed the lib, and bake that dir into the binary's rpath so the
# loader can find libtclreadline-*.so (no-op on 22/24 where it's already on the
# standard path).
TCLRL_DIR=$(dirname "$(dpkg -L tcl-tclreadline | grep -m1 '/libtclreadline\.so$')")
cmake .. $cmake_args -DBUILD_TESTS=OFF -DCMAKE_LIBRARY_PATH="$TCLRL_DIR" \
    -DCMAKE_INSTALL_RPATH="$TCLRL_DIR" -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON
make -j${NPROC:-$(nproc)}
$SUDO_INSTALL make install

cd -
