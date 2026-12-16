"""Pick a JDK an old Gradle build can run on.

Gradle refuses to start on a newer JDK than it knows (Gradle 7.6 on JDK 21 fails with "Unsupported
class file major version 65"). The worker's default java is the newest JDK; when the project's
Gradle wrapper is older, its commands run with the newest installed JDK that Gradle supports.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

JVM_DIRS = (Path("/usr/lib/jvm"), Path("/opt/java"), Path("/usr/local/lib/jvm"))
# Oldest Gradle that runs on each JDK (https://docs.gradle.org/current/userguide/compatibility.html)
GRADLE_FOR_JDK = {25: (9, 1), 24: (8, 14), 23: (8, 10), 22: (8, 8), 21: (8, 5), 17: (7, 3),
                  11: (5, 0), 8: (2, 0)}  # fmt: skip


def installed_jdks() -> dict[int, Path]:
    """Major version -> JAVA_HOME for every JDK found on this machine."""
    found: dict[int, Path] = {}
    for key, value in os.environ.items():  # JAVA_HOME_17_X64 (GitHub runners) and friends
        if m := re.fullmatch(r"JAVA_HOME_(\d+)(?:_[A-Z0-9]+)?", key):
            home = Path(value)
            if (home / "bin" / "java").exists():
                found.setdefault(int(m[1]), home)
    for root in JVM_DIRS:
        if not root.is_dir():
            continue
        for home in sorted(root.iterdir()):
            m = re.search(r"(?:^|[-_.a-z])(\d+)(?:[._-]|$)", home.name)
            if m and (home / "bin" / "javac").exists() and not home.is_symlink():
                major = int(m[1])
                if major == 1 and (m2 := re.search(r"1\.(\d+)", home.name)):
                    major = int(m2[1])  # java-1.17.0-openjdk style names
                found.setdefault(major, home)
    return found


def gradle_wrapper_version(root: Path) -> tuple[int, int] | None:
    props = root / "gradle" / "wrapper" / "gradle-wrapper.properties"
    try:
        text = props.read_text(errors="replace")
    except OSError:
        return None
    if m := re.search(r"gradle-(\d+)\.(\d+)", text):
        return int(m[1]), int(m[2])
    return None


def highest_supported_jdk(gradle: tuple[int, int]) -> int:
    supported = [jdk for jdk, oldest in GRADLE_FOR_JDK.items() if gradle >= oldest]
    return max(supported) if supported else 8


def jdk_env_for_gradle(root: Path, jdks: dict[int, Path] | None = None) -> dict[str, str]:
    """JAVA_HOME and PATH for the project's Gradle wrapper, or {} to keep the default JDK."""
    version = gradle_wrapper_version(root)
    if version is None:
        return {}
    limit = highest_supported_jdk(version)
    jdks = installed_jdks() if jdks is None else jdks
    if not jdks or max(jdks) <= limit:
        return {}  # the default (newest) JDK is fine
    usable = [major for major in jdks if major <= limit]
    if not usable:
        return {}
    home = jdks[max(usable)]
    path = os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    return {"JAVA_HOME": str(home), "PATH": f"{home / 'bin'}{os.pathsep}{path}"}
