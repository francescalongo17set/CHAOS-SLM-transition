import subprocess

import update_assets as b

OLD, NEW = "a" * 40, "b" * 40
OLD256, NEW256 = "1234abcd" + "0" * 50 + "ef0123", "9999ffff" + "0" * 50 + "aa0000"


def repo(tmp_path):
    files = {
        "code.py": f'REV = "{OLD}"\n',
        "doc.md": f"pinned {OLD[:8]}, sha256 {b.short_sha256(OLD256)}\n",
        "model.py": f'SHA = "{OLD256}"\n',
        "runs/old/run.json": f'{{"rev": "{OLD}"}}',  # history: must keep the value it was produced with
        "longer.txt": OLD + "c\n",  # not the same value: part of a longer hex run
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    return tmp_path


def test_replaces_every_spelling_and_leaves_history(tmp_path):
    root = repo(tmp_path)
    b.replace_everywhere(root, b.variants(OLD, NEW, "sha") + b.variants(OLD256, NEW256, "sha256"))
    assert (root / "code.py").read_text() == f'REV = "{NEW}"\n'
    assert (root / "doc.md").read_text() == f"pinned {NEW[:8]}, sha256 {b.short_sha256(NEW256)}\n"
    assert (root / "model.py").read_text() == f'SHA = "{NEW256}"\n'
    assert OLD in (root / "runs/old/run.json").read_text()
    assert (root / "longer.txt").read_text() == OLD + "c\n"
    assert "code.py" not in b.leftovers(root, [OLD, OLD256])


def test_pin_must_match_exactly_once(tmp_path):
    (tmp_path / "f.py").write_text(f'REV = "{OLD}"\nREV = "{NEW}"\n')
    try:
        b.read_pin(tmp_path, "f.py", r'^REV = "([0-9a-f]{40})"')
    except SystemExit:
        return
    raise AssertionError("two matches must stop the run")
