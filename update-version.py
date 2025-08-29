from datetime import datetime
from flask import Flask, jsonify
import click
from flask.cli import with_appcontext

VERSION_FILE = ".build-version"


def read_versions():
    versions = {}
    with open(VERSION_FILE, "r") as f:
        for line in f:
            if ":" in line:
                key, val = line.strip().split(":", 1)
                versions[key.strip()] = val.strip()
    return versions


def write_versions(versions):
    with open(VERSION_FILE, "w") as f:
        for k, v in versions.items():
            f.write(f"{k}: {v}\n")


def bump_version(version_str: str) -> str:
    """Auto-increment PATCH version (x.y.z → x.y.(z+1))"""
    try:
        major, minor, patch = map(int, version_str.split("."))
    except ValueError:
        major, minor, patch = 1, 0, 0
    patch += 1
    return f"{major}.{minor}.{patch}"

def create_app():
    app = Flask(__name__)

    @app.route("/update-version", methods=["POST"])
    def update_version():
        versions = read_versions()

        current_version = versions.get("Version no", "1.0.0")
        versions["Version no"] = bump_version(current_version)

        versions["Date"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if "Author" not in versions:
            versions["Author"] = "RTO"

        write_versions(versions)
        return jsonify({"message": "Version updated", "versions": versions})

    return app


# ----------------------
# CLI Command
# ----------------------
@click.command("update.version")
@with_appcontext
def update_version_command():
    versions = read_versions()

    current_version = versions.get("Version no", "1.0.0")
    versions["Version no"] = bump_version(current_version)

    versions["Date"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if "Author" not in versions:
        versions["Author"] = "RTO"

    write_versions(versions)
    click.echo(f"Updated version file: {versions}")


# ----------------------
# Create app + register CLI
# ----------------------
app = create_app()
app.cli.add_command(update_version_command)
