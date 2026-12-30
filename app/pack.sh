#!/bin/sh
# Put what the app starts into app/python: Python, the locked packages, the hub, and the simulated agents with the demo.
#     app/pack.sh
# It is for the computer that it runs on. Nothing may be written there later, because the app is signed: so everything is compiled here,
# and in the way that Python never compiles again.
set -eu
cd "$(dirname "$0")/.."
rm -rf app/python app/build
uv python install 3.13.14 --install-dir app/build --no-bin
mv app/build/cpython-3.13.14-* app/python
rm -rf app/build
python=app/python/bin/python3
uv export --locked --no-default-groups --quiet --output-file app/python/requirements.txt
uv pip install --python "$python" --break-system-packages --only-binary :all: --require-hashes --link-mode copy -r app/python/requirements.txt
site=$("$python" -I -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
mkdir "$site/tests"
cp -R agent_room "$site"
cp -R tests/__init__.py tests/util.py tests/m2_util.py tests/m3_demo.py tests/fakes tests/fixtures "$site/tests"
"$python" -I -m compileall -q -f --invalidation-mode unchecked-hash app/python/lib
