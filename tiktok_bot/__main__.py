import argparse
import fcntl
import json
import logging

from . import backgrounds, config, db, notify, pipeline, render


def main() -> None:
    parser = argparse.ArgumentParser(prog="tiktok_bot")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="täglicher Lauf")
    run.add_argument("--force", action="store_true", help="auch wenn es heute schon ein Video gibt")
    sub.add_parser("demo", help="Testvideo ohne API-Keys rendern")
    sub.add_parser("list", help="letzte Videos anzeigen")
    library = sub.add_parser("backgrounds", help="Blender-Szenen vorrendern (einmalig)")
    library.add_argument("--scene", choices=backgrounds.SCENES)
    sub.add_parser("stats", help="Zahlen holen")
    for name in ("approve", "reject"):
        sub.add_parser(name).add_argument("id", type=int)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = config.load()

    if args.command == "demo":
        out = cfg["data_dir"] / "demo.mp4"
        demo = ["Dein Handy hat mehr Rechenleistung als die Computer der Mondlandung.",
             "Der Bordcomputer von Apollo lief mit etwa einem Megahertz.",
             "Heutige Smartphones takten tausende Male schneller.",
             "Hättest du das gedacht?"]
        visuals = [{"scene": s} for s in backgrounds.SCENES]
        clips, _ = backgrounds.pick_shots(len(demo), visuals, cfg, 1, ["blender"])
        render.render(demo, cfg["voice"], out, backgrounds=clips, speed=cfg.get("speed", 1.25), speaker=cfg.get("speaker"), beat=cfg.get("beat", True),
                      headline="Dein Handy gegen Apollo", cards=[None, {"big": "1 MHz", "label": "Apollo-Bordcomputer"},
                                                                 {"big": "1000 mal", "label": "schneller getaktet"}, None])
        print(out)
        return

    if args.command == "backgrounds":
        backgrounds.build_library(cfg, args.scene)
        return

    con = db.connect(cfg["data_dir"])
    if args.command == "list":
        for r in con.execute("SELECT * FROM videos ORDER BY id DESC LIMIT 20"):
            views = json.loads(r["metrics"]).get("views", "-") if r["metrics"] else "-"
            print(f"{r['id']:>4}  {r['created'][:10]}  {r['status']:<9} {r['format']:<7} "
                  f"Views: {views:<8} {'/'.join(json.loads(r['script']).get('variant', {}).values()):<14} {r['title']}")
        return

    lock = (cfg["data_dir"] / "lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # nie zwei Läufe gleichzeitig
    except BlockingIOError:
        raise SystemExit("Es läuft bereits ein Durchgang.")

    try:
        if args.command == "run":
            pipeline.run(cfg, con, force=args.force)
        elif args.command == "stats":
            print(f"{pipeline.collect(con)} Videos aktualisiert")
        elif args.command == "approve":
            pipeline.publish(cfg, con, args.id)
        elif args.command == "reject":
            db.update(con, args.id, status="rejected")
    except Exception as error:
        notify.send(f"Fehler im TikTok-Bot ({args.command}): {type(error).__name__}: {error}")
        raise


if __name__ == "__main__":
    main()
