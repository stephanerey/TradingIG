"""Archivage local V1 et index de consultation uniquement. Aucun accès à IG."""

import argparse
import sqlite3
from pathlib import Path

from trading_ig_assistant.v2.recovery import migrate, restore, snapshot, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    save = commands.add_parser("snapshot", help="Copier la base vers un nouveau dossier")
    save.add_argument("database", type=Path)
    save.add_argument("bundle", type=Path)
    save.add_argument("--config", type=Path, help="Fichier de préférences JSON")
    save.add_argument("--log", type=Path, action="append", default=[], help="Journal à conserver")
    for name, argument in (("verify", ""), ("migrate", "index"), ("restore", "destination")):
        command = commands.add_parser(name)
        command.add_argument("bundle", type=Path)
        if argument:
            command.add_argument(argument, type=Path)
    args = parser.parse_args()
    try:
        if args.action == "snapshot":
            snapshot(args.database, args.bundle, config=args.config, logs=args.log)
            print("Copie contrôlée. Conserver ce dossier localement.")
        elif args.action == "verify":
            result = verify(args.bundle)
            print(f"Parité vérifiée sur {len(result['legacy']['tables'])} tables.")
        elif args.action == "migrate":
            count = migrate(args.bundle, args.index)
            print(f"{count} éléments V1 consultables. Aucune condition réarmée.")
        else:
            restore(args.bundle, args.destination)
            print("Restauration vérifiée dans un nouveau dossier. Original inchangé.")
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
        parser.exit(
            1,
            f"Contrôle interrompu ({type(error).__name__}). "
            "Conserver la source et vérifier les chemins, le schéma et les empreintes.\n",
        )


if __name__ == "__main__":
    main()
