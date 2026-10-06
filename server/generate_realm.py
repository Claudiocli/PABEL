"""Fill realm-org.template.json with the secrets from .env.

Keycloak's --import-realm reads a plain JSON file, so these values cannot
be injected as container environment variables; this script does the
substitution once, before `nerdctl compose up`, so the real
realm-org.json (with real secrets) never has to be a template and never
has to be committed.

What gets substituted is only the three demo users' passwords. No
client_secret belongs in this file, or in .env: installations are created
at runtime, one per employee, by `admin.py onboard` /
`agents_admin.py create-installation`, which mint the Keycloak client and
its Postgres row together.

An earlier version of this template also pre-provisioned two agent
installation clients with fixed ids and .env-held secrets, to work around
Keycloak running `start-dev` with its database inside the container and no
volume - removing that container destroys every client created at runtime,
while the agent_installations rows in Postgres survive and go on pointing
at clients that no longer exist. That worked around the symptom and
introduced a worse problem: nothing ever created the matching Postgres
rows, so the two clients were unusable orphans that made the from-zero
flow ambiguous. The honest fix is to re-run `onboard` after replacing the
Keycloak container.

Usage:  python generate_realm.py
"""

import re
from pathlib import Path

import env

SERVICE_DIR = Path(__file__).resolve().parent
TEMPLATE = SERVICE_DIR / "realm-org.template.json"
OUTPUT = SERVICE_DIR / "realm-org.json"

PLACEHOLDERS = ("ALICE_PASSWORD", "BOB_PASSWORD", "CHARLIE_PASSWORD")


def main():
    values = dict(zip(PLACEHOLDERS, env.require(*PLACEHOLDERS)))
    text = TEMPLATE.read_text(encoding="utf-8")
    for name, value in values.items():
        text = text.replace("{{%s}}" % name, value)

    # A placeholder this script doesn't know about would otherwise reach
    # Keycloak literally - a client whose secret is the string
    # "{{SOMETHING}}", which authenticates nothing and fails much later,
    # as an unexplained 401.
    left_over = sorted(set(re.findall(r"\{\{(\w+)\}\}", text)))
    if left_over:
        raise SystemExit(
            f"error: no value for {', '.join(left_over)} - add each one to "
            f"PLACEHOLDERS in {Path(__file__).name} and to server/.env")

    OUTPUT.write_text(text, encoding="utf-8")
    print(f"{OUTPUT} generated from {TEMPLATE.name} and server/.env")


if __name__ == "__main__":
    main()
