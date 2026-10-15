"""Run every test:  python tests/run_all.py   (needs: pip install pydantic)"""
import importlib.util, pathlib, sys
root = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
failed = total = 0
for path in sorted((root / "tests").glob("test_*.py")):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    for name in sorted(n for n in dir(mod) if n.startswith("test_")):
        total += 1
        try:
            getattr(mod, name)(); print("pass", path.stem, name)
        except Exception as e:
            failed += 1; print("FAIL", path.stem, name, repr(e))
print(f"{total - failed}/{total} passed")
sys.exit(1 if failed else 0)
