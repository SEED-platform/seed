#!/bin/sh
# Installs SEED's locked Python dependencies into the image's virtual environment on Alpine (musl). Arguments are passed
# to `uv sync`, e.g. --no-dev.
#
# PyPI has no musl wheels for some of OpenDSM's dependencies, so they are built here:
#   - llvmlite and numba, scikit-learn and, on ARM, matplotlib build from their source distributions;
#   - nlopt has no source distribution at all, so its Python bindings are built from the tag of the locked version.
# The NLOPT_* values must match the nlopt version in backend/uv.lock.
set -eu

NLOPT_REPO="https://github.com/DanielBok/nlopt-python"
NLOPT_TAG="2.11.0"
NLOPT_COMMIT="b4d2871ff46e31b18aa0d45ad861fdfcd43202c3"

# uv's Python was built with clang and passes clang-only flags to extensions. llvmlite needs LLVM 22.
export CC=clang CXX=clang++ LLVM_CONFIG=/usr/lib/llvm22/bin/llvm-config

# matplotlib's bundled FreeType and Qhull are downloaded during the build; use Alpine's instead. With clang its
# link-time optimization leaves archives GNU ld cannot index.
uv sync --frozen --managed-python --no-install-project --no-install-package nlopt \
    --config-settings-package "matplotlib:setup-args=-Dsystem-freetype=true" \
    --config-settings-package "matplotlib:setup-args=-Dsystem-qhull=true" \
    --config-settings-package "matplotlib:setup-args=-Db_lto=false" \
    "$@"

source_dir="$(mktemp -d)"
wheel_dir="$(mktemp -d)"
git clone --quiet --depth 1 --branch "${NLOPT_TAG}" --recurse-submodules --shallow-submodules \
    "${NLOPT_REPO}" "${source_dir}"
actual="$(git -C "${source_dir}" rev-parse HEAD)"
if [ "${actual}" != "${NLOPT_COMMIT}" ]; then
    echo "nlopt tag ${NLOPT_TAG} is ${actual}, expected ${NLOPT_COMMIT}" >&2
    exit 1
fi
uv build --quiet --python "${UV_PROJECT_ENVIRONMENT}/bin/python" --wheel --out-dir "${wheel_dir}" "${source_dir}"
uv pip install --python "${UV_PROJECT_ENVIRONMENT}/bin/python" --no-deps "${wheel_dir}"/nlopt-*.whl
rm -rf "${source_dir}" "${wheel_dir}"

"${UV_PROJECT_ENVIRONMENT}/bin/python" -c "import llvmlite.binding, nlopt, numba, opendsm.eemeter, sklearn"
