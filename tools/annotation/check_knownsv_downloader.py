#!/usr/bin/env python3
"""Offline downloader integration check; no remote data or services are used."""
import csv
import gzip
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

SCRIPT = Path(__file__).with_name("download_knownsv_resources.sh")
SHIM = r'''#!/usr/bin/env python3
import fcntl, hashlib, os, pathlib, sys
tool = pathlib.Path(sys.argv[0]).name
if tool == "flock":
    try: fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: sys.exit(1)
elif tool == "stat":
    print(pathlib.Path(sys.argv[-1]).stat().st_size)
elif tool in ("sha256sum", "md5sum"):
    data = pathlib.Path(sys.argv[-1]).read_bytes()
    print(hashlib.new("sha256" if tool == "sha256sum" else "md5", data).hexdigest(), sys.argv[-1])
elif tool == "wget":
    assert "-c" in sys.argv
    out = pathlib.Path(sys.argv[sys.argv.index("-O")+1])
    url = next(x for x in sys.argv if x.startswith("https://"))
    name = url.rsplit("/", 1)[1]
    payload = pathlib.Path(os.environ["FIXTURES"], name).read_bytes()
    if name == "resume.gz" and os.environ.get("FAIL_DOWNLOAD") == "1":
        out.write_bytes(payload[:8]); sys.exit(4)
    prior = out.read_bytes() if out.exists() else b""
    assert not prior or payload.startswith(prior)
    out.write_bytes(payload)
'''
def run(args, env, expected=0):
    result = subprocess.run(["bash", str(SCRIPT), *args], env=env,
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == expected, (result.returncode, result.stdout, result.stderr)
    return result.stdout

def main():
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)
    base_env = os.environ.copy()
    base_env.pop("RESOURCE_ROOT", None)
    default = run(["--plan"], base_env)
    assert "Selected 58 files" in default and default.count("nohup wget -c") == 58
    assert "Destination: "+base_env["HOME"]+"/AnnotSDSV/resource/releases/2026-10-05" in default
    other_user = dict(base_env, HOME="/home/another-user")
    assert "Destination: /home/another-user/AnnotSDSV/resource/releases/2026-10-05" in run(["--plan"], other_user)
    override = dict(other_user, RESOURCE_ROOT="/scratch/user-resources")
    assert "Destination: /scratch/user-resources" in run(["--plan"], override)
    assert "Destination: /scratch/explicit" in run(["--plan", "--root", "/scratch/explicit"], override)
    all_files = run(["--plan", "--legacy", "--benchmark", "--extended",
                     "--opentargets", "--experimental"], base_env)
    assert "Selected 145 files" in all_files and all_files.count("nohup wget -c") == 145
    with tempfile.TemporaryDirectory(prefix="sdfa-download-test-") as temp:
        temp = Path(temp)
        binaries = temp / "bin"
        fixtures = temp / "fixtures"
        binaries.mkdir(); fixtures.mkdir()
        for name in ("wget", "sha256sum", "md5sum", "stat", "flock"):
            p = binaries / name
            p.write_text(SHIM); p.chmod(0o755)
        for name in ("ok.gz", "resume.gz", "wrong.gz"):
            (fixtures / name).write_bytes(gzip.compress(b"real fixture record\n", mtime=0))
        (fixtures / "invalid.gz").write_bytes(b"not a gzip stream\n")
        env = dict(base_env, PATH=str(binaries)+os.pathsep+base_env["PATH"],
                   FIXTURES=str(fixtures), FAIL_DOWNLOAD="1", MAX_JOBS="2")
        root = temp / "resources"
        custom = temp / "custom.tsv"
        def row(name, md5=None, assembly="GRCh38", path=None):
            md5 = md5 or hashlib.md5((fixtures / name).read_bytes()).hexdigest()
            return "\t".join(("Fixture", assembly, "population", "test",
                              path or "GRCh38/raw/"+name, "https://example.org/"+name, md5))
        custom.write_text("\n".join((row("ok.gz"), row("resume.gz"),
                                     row("wrong.gz", "0"*32), row("invalid.gz")))+"\n")
        args = ["--root", str(root), "--custom-only", "--custom-tsv", str(custom)]
        run(args, env, expected=1)
        def statuses():
            with (root / "download-manifest.tsv").open() as handle:
                return {r["local_path"]: r["status"] for r in csv.DictReader(handle, delimiter="\t")}
        st = statuses()
        assert st["GRCh38/raw/ok.gz"] == "VERIFIED"
        assert st["GRCh38/raw/resume.gz"] == "FAILED_WGET_4"
        assert st["GRCh38/raw/wrong.gz"] == "FAILED_CHECKSUM_OR_FORMAT"
        assert st["GRCh38/raw/invalid.gz"] == "FAILED_CHECKSUM_OR_FORMAT"
        assert (root / "GRCh38/raw/resume.gz.part").read_bytes() == (fixtures / "resume.gz").read_bytes()[:8]
        assert not (root / "GRCh38/raw/wrong.gz").exists()
        custom.write_text(row("ok.gz")+"\n"+row("resume.gz")+"\n")
        env["FAIL_DOWNLOAD"] = "0"
        run(args, env)
        assert statuses()["GRCh38/raw/ok.gz"] == "VERIFIED_EXISTING"
        assert statuses()["GRCh38/raw/resume.gz"] == "VERIFIED"
        assert not (root / "GRCh38/raw/resume.gz.part").exists()
        run(args+["--verify"], env)
        assert all(v == "VERIFIED_EXISTING" for v in statuses().values())
        # No publisher MD5: the first accepted SHA-256 must remain a baseline.
        custom.write_text(row("ok.gz", "-")+"\n")
        (root / "GRCh38/raw/ok.gz").write_bytes(gzip.compress(b"corrupted record\n", mtime=0))
        run(args+["--verify"], env, expected=1)
        assert statuses()["GRCh38/raw/ok.gz"] == "FAILED_EXISTING_FILE"
        assert (root / "GRCh38/raw/ok.gz").exists()
        custom.write_text(row("ok.gz")+"\n"+row("ok.gz")+"\n")
        run(args+["--plan"], env, expected=2)
        custom.write_text(row("ok.gz", path="../escape.gz")+"\n")
        run(args+["--plan"], env, expected=2)
        custom.write_text(row("ok.gz", assembly="CHM13")+"\n")
        run(args+["--plan"], env, expected=2)
    print("PASS: current-user HOME, environment/CLI root overrides, syntax, 58/145 plans, download/MD5/gzip failures, resume, skip, offline verification, SHA baseline, duplicate/path/assembly rejection")

if __name__ == "__main__":
    main()
