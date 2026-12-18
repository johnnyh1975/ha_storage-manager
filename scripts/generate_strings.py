"""Generate strings.json and translations from one place (en + de).

Run from the repository root: python3 scripts/generate_strings.py
"""

import json
from pathlib import Path


def build(lang):
    de = lang == "de"

    def t(en: str, g: str) -> str:
        return g if de else en

    opt_fields = {
        "low_space_percent": (
            t("Warn below free space", "Warnen unter freiem Speicher"),
            t(
                "Create a repair issue when free space drops below this share.",
                "Reparaturmeldung, wenn der freie Speicher unter diesen Anteil fällt.",
            ),
        ),
        "forecast_warning_days": (
            t("Warn when full within", "Warnen, wenn voll in weniger als"),
            t(
                "Days until the disk is full according to the growth trend.",
                "Tage bis der Speicher laut Wachstumstrend voll ist.",
            ),
        ),
        "backup_rotation": (
            t("Rotate local backups", "Lokale Backups rotieren"),
            t(
                "Delete local backup copies that fall outside the daily/weekly/monthly schedule when you run a cleanup.",
                "Lokale Backup-Kopien außerhalb des Tages-/Wochen-/Monatsschemas beim Aufräumen löschen.",
            ),
        ),
        "keep_daily": (t("Keep daily", "Tägliche behalten"), None),
        "keep_weekly": (t("Keep weekly", "Wöchentliche behalten"), None),
        "keep_monthly": (t("Keep monthly", "Monatliche behalten"), None),
        "require_offsite": (
            t("Only delete if stored elsewhere", "Nur löschen, wenn extern vorhanden"),
            t(
                "Keep a local copy unless the same backup exists on another location (NAS, cloud).",
                "Lokale Kopie behalten, solange dasselbe Backup nicht an einem anderen Ort (NAS, Cloud) liegt.",
            ),
        ),
        "backup_before_delete": (
            t(
                "Back up before deleting from the database",
                "Vor dem Löschen in der Datenbank sichern",
            ),
            t(
                "Before history or statistics are deleted, a backup of Home Assistant with the database is created and verified. A backup with the database from the last six hours is reused.",
                "Bevor Verlauf oder Statistiken gelöscht werden, wird ein Backup von Home Assistant mit Datenbank erstellt und geprüft. Ein Backup mit Datenbank aus den letzten sechs Stunden wird wiederverwendet.",
            ),
        ),
        "targeted_backup": (
            t(
                "Targeted backup with undo instead of a full backup",
                "Gezielte Sicherung mit Rückgängig statt vollem Backup",
            ),
            t(
                "For orphaned history, statistics, dead entities and events, only the rows that are deleted are saved, and the history offers Undo. If that is not possible (too many rows, too little space), the full backup is created as before. The global purge always uses the full backup.",
                "Bei verwaisten Verläufen, Statistiken, toten Entitäten und Ereignissen werden nur die gelöschten Zeilen gesichert, und der Verlauf bietet „Rückgängig“. Geht das nicht (zu viele Zeilen, zu wenig Platz), wird wie bisher ein volles Backup erstellt. Der globale Purge nutzt immer das volle Backup.",
            ),
        ),
        "nightly_run": (
            t("Nightly maintenance at 04:37", "Nächtliche Pflege um 04:37"),
            t(
                "Applies the retention tiers and the long-term statistics limits every night. Turn it off to run the action storage_manager.run_nightly from your own automation instead.",
                "Wendet jede Nacht die Aufbewahrungsstufen und die Grenzen der Langzeitstatistik an. Ausschalten, um stattdessen die Aktion storage_manager.run_nightly aus einer eigenen Automation zu starten.",
            ),
        ),
        "update_interval": (t("Update interval", "Aktualisierungsintervall"), None),
        "analysis_hour": (t("Daily database analysis at", "Tägliche Datenbankanalyse um"), None),
        "extra_folders": (
            t("More folders for the folder explorer", "Weitere Ordner für den Ordner-Explorer"),
            t(
                "Absolute paths of folders the folder explorer may also scan, for example a mounted drive. Read-only: nothing in them is changed or deleted. System folders such as /proc are not allowed.",
                "Absolute Pfade von Ordnern, die der Ordner-Explorer zusätzlich durchsuchen darf, zum Beispiel ein eingebundenes Laufwerk. Nur lesend: Darin wird nichts geändert oder gelöscht. Systemordner wie /proc sind nicht erlaubt.",
            ),
        ),
    }
    data = {k: v[0] for k, v in opt_fields.items()}
    desc = {k: v[1] for k, v in opt_fields.items() if v[1]}
    s = {
        "config": {
            "step": {
                "user": {
                    "title": "Storage Manager",
                    "description": t(
                        "Adds a sidebar panel that shows what uses your disk and lets you reclaim space safely. Nothing is deleted without your confirmation.",
                        "Fügt ein Seitenleisten-Panel hinzu, das zeigt, was Speicher belegt, und ihn sicher freigibt. Ohne deine Bestätigung wird nichts gelöscht.",
                    ),
                }
            },
            "abort": {
                "already_configured": t(
                    "Storage Manager is already set up.",
                    "Storage Manager ist bereits eingerichtet.",
                ),
                "single_instance_allowed": t(
                    "Storage Manager is already set up.",
                    "Storage Manager ist bereits eingerichtet.",
                ),
            },
        },
        "options": {
            "step": {
                "init": {
                    "title": t("Storage Manager options", "Storage Manager Optionen"),
                    "data": data,
                    "data_description": desc,
                }
            },
            "error": {
                "folder_not_absolute": t(
                    "Enter absolute paths that start with /.",
                    "Gib absolute Pfade an, die mit / beginnen.",
                ),
                "folder_system": t(
                    "System folders (/, /proc, /sys, /dev, /run) can't be scanned.",
                    "Systemordner (/, /proc, /sys, /dev, /run) können nicht durchsucht werden.",
                ),
                "folder_symlink": t(
                    "That path is a symbolic link. Enter the folder it points to.",
                    "Der Pfad ist ein symbolischer Link. Gib den Ordner an, auf den er zeigt.",
                ),
                "folder_missing": t(
                    "That folder does not exist or is not visible to Home Assistant.",
                    "Den Ordner gibt es nicht, oder Home Assistant sieht ihn nicht.",
                ),
            },
        },
        "entity": {
            "sensor": {
                "disk_free": {"name": t("Free disk space", "Freier Speicher")},
                "disk_used_percent": {"name": t("Disk used", "Speicher belegt")},
                "days_until_full": {"name": t("Days until full", "Tage bis voll")},
                "growth_per_day": {"name": t("Growth per day", "Wachstum pro Tag")},
                "database_size": {"name": t("Database size", "Datenbankgröße")},
                "local_backups_size": {"name": t("Local backups", "Lokale Backups")},
                "reclaimable": {"name": t("Reclaimable", "Freigebbar")},
                "freed_total": {"name": t("Freed in total", "Insgesamt freigegeben")},
            },
            "button": {
                "safe_cleanup": {"name": t("Safe cleanup", "Sicher aufräumen")},
                "analyze_database": {"name": t("Analyze database", "Datenbank analysieren")},
                "repack_database": {"name": t("Repack database", "Datenbank neu packen")},
            },
        },
        "issues": {
            "low_space": {
                "title": t("Disk space is running low", "Der Speicher wird knapp"),
                "fix_flow": {
                    "step": {
                        "confirm": {
                            "title": t("Safe cleanup", "Sicher aufräumen"),
                            "description": t(
                                "{free} free ({percent} % of the disk).\n\nThis removes local backup copies outside your rotation ({backups}) and regenerable files such as caches and old logs ({files}).\n\nFor database cleanup open the [Storage Manager panel]({panel}).",
                                "{free} frei ({percent} % des Speichers).\n\nDas entfernt lokale Backup-Kopien außerhalb deiner Rotation ({backups}) und Dateien, die sich neu erzeugen, z. B. Caches und alte Logs ({files}).\n\nFür die Datenbank öffne das [Storage-Manager-Panel]({panel}).",
                            ),
                        }
                    },
                    "abort": {
                        "not_loaded": t(
                            "Storage Manager is not loaded.", "Storage Manager ist nicht geladen."
                        ),
                        "nothing_to_clean": t(
                            "Nothing can be removed safely right now. Open the [Storage Manager panel]({panel}) to shorten the retention of the largest database entities.",
                            "Gerade lässt sich nichts gefahrlos entfernen. Öffne das [Storage-Manager-Panel]({panel}), um die Aufbewahrung der größten Datenbank-Entitäten zu verkürzen.",
                        ),
                    },
                },
            },
            "disk_full_forecast": {
                "title": t("Disk will be full soon", "Der Speicher ist bald voll"),
                "fix_flow": {
                    "step": {
                        "confirm": {
                            "title": t("Safe cleanup", "Sicher aufräumen"),
                            "description": t(
                                "{free} free ({percent} % of the disk).\n\nThis removes local backup copies outside your rotation ({backups}) and regenerable files ({files}).\n\nFor database cleanup open the [Storage Manager panel]({panel}).",
                                "{free} frei ({percent} % des Speichers).\n\nDas entfernt lokale Backup-Kopien außerhalb deiner Rotation ({backups}) und Dateien, die sich neu erzeugen ({files}).\n\nFür die Datenbank öffne das [Storage-Manager-Panel]({panel}).",
                            ),
                        }
                    },
                    "abort": {
                        "not_loaded": t(
                            "Storage Manager is not loaded.", "Storage Manager ist nicht geladen."
                        ),
                        "nothing_to_clean": t(
                            "Nothing can be removed safely right now. Open the [Storage Manager panel]({panel}) to shorten the retention of the largest database entities.",
                            "Gerade lässt sich nichts gefahrlos entfernen. Öffne das [Storage-Manager-Panel]({panel}), um die Aufbewahrung der größten Datenbank-Entitäten zu verkürzen.",
                        ),
                    },
                },
            },
            "restart_required": {
                "title": t(
                    "Restart to apply recorder exclusions",
                    "Neustart für Recorder-Ausschlüsse nötig",
                ),
                "fix_flow": {
                    "step": {
                        "init": {
                            "title": t("Restart Home Assistant", "Home Assistant neu starten"),
                            "description": t(
                                "The recorder reads its filters only at startup. {count} changed entities take effect after a restart.",
                                "Der Recorder liest seine Filter nur beim Start. {count} geänderte Entitäten wirken erst nach einem Neustart.",
                            ),
                        }
                    }
                },
            },
            "packages_missing": {
                "title": t(
                    "Set up packages to stop recording entities",
                    "Packages einrichten, um Entitäten nicht aufzuzeichnen",
                ),
                "fix_flow": {
                    "step": {
                        "init": {
                            "title": t("Set up packages", "Packages einrichten"),
                            "description": t(
                                "Storage Manager writes recorder exclusions into its own package file and never changes your configuration.yaml. Add these lines to it yourself (if it already has a homeassistant: section, add only the packages: line under it), then confirm here and restart:\n\n```yaml\n{snippet}```",
                                "Storage Manager schreibt Recorder-Ausschlüsse in eine eigene Package-Datei und ändert deine configuration.yaml nie. Füge diese Zeilen selbst ein (gibt es schon einen Abschnitt homeassistant:, dann nur die Zeile packages: darunter), bestätige hier und starte neu:\n\n```yaml\n{snippet}```",
                            ),
                        }
                    },
                    "error": {
                        "not_found": t(
                            "The packages line is not in configuration.yaml yet.",
                            "Die Zeile packages: steht noch nicht in der configuration.yaml.",
                        )
                    },
                },
            },
            "heavy_writers": {
                "title": t(
                    "Entities suddenly write far more history",
                    "Entitäten schreiben plötzlich viel mehr Verlauf",
                ),
                "description": t(
                    "{count} entities write at least ten times as many rows per day as usual (usual → now): {entities}\n\nThis often follows an update of a device or an integration. Open Storage Manager → Database to see the entity, shorten its history or switch it off, or mark the new rate as normal there. Throttling at the source (for example in ESPHome) helps most.",
                    "{count} Entitäten schreiben mindestens zehnmal so viele Zeilen pro Tag wie üblich (üblich → jetzt): {entities}\n\nDas passiert oft nach einem Update eines Geräts oder einer Integration. In Storage Manager → Datenbank siehst du die Entität, kannst den Verlauf kürzen, die Aufzeichnung abschalten oder die neue Rate als normal markieren. Am meisten hilft Drosseln an der Quelle, zum Beispiel in ESPHome.",
                ),
            },
            "database_damaged": {
                "title": t(
                    "The recorder database is damaged", "Die Recorder-Datenbank ist beschädigt"
                ),
                "description": t(
                    "SQLite's integrity check found errors: {details}\n\nStorage Manager deletes nothing from the database until a check passes again. When Home Assistant itself runs into the damage, it moves the database aside and starts a new, empty one. See the recorder documentation for your options, restore a backup if you need the old history, and run the check again from the Storage Manager panel.",
                    "Die Integritätsprüfung von SQLite hat Fehler gefunden: {details}\n\nStorage Manager löscht nichts aus der Datenbank, bis eine Prüfung wieder bestanden ist. Stößt Home Assistant selbst auf den Schaden, legt es die Datenbank beiseite und beginnt eine neue, leere. Die Recorder-Dokumentation beschreibt die Möglichkeiten. Stelle ein Backup wieder her, wenn du den alten Verlauf brauchst, und starte die Prüfung danach im Storage-Manager-Panel erneut.",
                ),
            },
            "schema_unknown": {
                "title": t(
                    "Storage Manager does not know this recorder schema",
                    "Storage Manager kennt dieses Recorder-Schema nicht",
                ),
                "description": t(
                    "The recorder database (schema {version}) lacks what Storage Manager's own queries need: {missing}.\n\nThe analysis, the cleanups in the database and the limit for long-term statistics are switched off until Storage Manager is updated; nothing has been changed. Backups, files, retention by tier, the recorder settings and undo keep working.",
                    "Der Recorder-Datenbank (Schema {version}) fehlt, was die eigenen Abfragen von Storage Manager brauchen: {missing}.\n\nAnalyse, Aufräumen in der Datenbank und die Grenze für die Langzeitstatistik sind abgeschaltet, bis Storage Manager aktualisiert ist; geändert wurde nichts. Backups, Dateien, Aufbewahrung nach Stufen, die Recorder-Einstellungen und „Rückgängig“ laufen weiter.",
                ),
            },
        },
        "exceptions": {
            "not_loaded": {
                "message": t("Storage Manager is not loaded.", "Storage Manager ist nicht geladen.")
            }
        },
        "selector": {
            "cleanup_targets": {
                "options": {
                    "backups": t("Local backups (rotation)", "Lokale Backups (Rotation)"),
                    "files": t("Caches and old logs", "Caches und alte Logs"),
                    "orphans": t("History of deleted entities", "Verlauf gelöschter Entitäten"),
                    "statistics": t(
                        "Statistics of deleted entities", "Statistiken gelöschter Entitäten"
                    ),
                    "purge": t("Purge old history now", "Alten Verlauf jetzt bereinigen"),
                    "repack": t("Repack database", "Datenbank neu packen"),
                    "docker": t(
                        "Unused Docker images (Supervisor)", "Ungenutzte Docker-Images (Supervisor)"
                    ),
                }
            },
            "retention_tier": {
                "options": {
                    "default": t("Default", "Standard"),
                    "7": t("7 days", "7 Tage"),
                    "3": t("3 days", "3 Tage"),
                    "1": t("1 day", "1 Tag"),
                    "drop": t("Last hour only", "Nur letzte Stunde"),
                }
            },
        },
        "services": {
            "cleanup": {
                "name": t("Clean up", "Aufräumen"),
                "description": t(
                    "Reclaim disk space. Defaults to the safe targets.",
                    "Gibt Speicher frei. Standardmäßig nur die sicheren Ziele.",
                ),
                "fields": {
                    "targets": {
                        "name": t("Targets", "Ziele"),
                        "description": t("What to clean.", "Was aufgeräumt wird."),
                    },
                    "dry_run": {
                        "name": t("Dry run", "Probelauf"),
                        "description": t(
                            "Only report what would be freed.", "Nur melden, was frei würde."
                        ),
                    },
                },
            },
            "run_nightly": {
                "name": t("Run the nightly maintenance", "Nächtliche Pflege ausführen"),
                "description": t(
                    "Apply the retention tiers and the long-term statistics limits now, as the nightly run does. Fires storage_manager_nightly_run when done.",
                    "Wendet Aufbewahrungsstufen und Grenzen der Langzeitstatistik jetzt an, wie der nächtliche Lauf. Löst danach storage_manager_nightly_run aus.",
                ),
            },
            "analyze_database": {
                "name": t("Analyze database", "Datenbank analysieren"),
                "description": t(
                    "Estimate the size of every recorded entity.",
                    "Schätzt die Größe jeder aufgezeichneten Entität.",
                ),
            },
            "set_retention": {
                "name": t("Set retention", "Aufbewahrung setzen"),
                "description": t(
                    "Keep the history of entities shorter than the global setting.",
                    "Verlauf von Entitäten kürzer als global aufbewahren.",
                ),
                "fields": {
                    "entity_id": {
                        "name": t("Entities", "Entitäten"),
                        "description": t("Entities to change.", "Zu ändernde Entitäten."),
                    },
                    "tier": {
                        "name": t("Retention", "Aufbewahrung"),
                        "description": t(
                            "How long history is kept.", "Wie lange der Verlauf bleibt."
                        ),
                    },
                    "purge_now": {
                        "name": t("Purge now", "Sofort bereinigen"),
                        "description": t(
                            "Delete older history immediately instead of at the next scheduled run.",
                            "Älteren Verlauf sofort löschen statt beim nächsten geplanten Lauf.",
                        ),
                    },
                },
            },
        },
    }
    return s


BASE = Path(__file__).resolve().parent.parent / "custom_components" / "storage_manager"


def _write(name: str, lang: str) -> None:
    text = json.dumps(build(lang), indent=2, ensure_ascii=False) + "\n"
    (BASE / name).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    _write("strings.json", "en")
    _write("translations/en.json", "en")
    _write("translations/de.json", "de")
