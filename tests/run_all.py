"""Run every test that doesn't need pytest:  python tests/run_all.py   (the full suite is python -m pytest)"""
import importlib.util, inspect, pathlib, sys
root = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
failed = total = 0
for path in sorted((root / "tests").glob("test_*.py")):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except BaseException as e:                     # pytest's "skip this file" isn't an ordinary Exception
        if type(e).__name__ != "Skipped":
            raise
        print("skip", path.stem, e); continue
    for name in sorted(n for n in dir(mod) if n.startswith("test_")):
        if any(p.default is p.empty for p in inspect.signature(getattr(mod, name)).parameters.values()):
            continue                               # takes a pytest fixture
        total += 1
        try:
            getattr(mod, name)(); print("pass", path.stem, name)
        except Exception as e:
            failed += 1; print("FAIL", path.stem, name, repr(e))
print(f"{total - failed}/{total} passed")
sys.exit(1 if failed else 0)
