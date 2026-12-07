"""Aprendizajes: los agentes PROPONEN, tú apruebas. Un aprendizaje de negocio solo se usa para ese negocio.
Solo puedes compartirlo con todo el sector (sin datos del cliente) si lo promueves tú."""
import json
import re

from . import db

PROMOTABLE = re.compile(r"^(services\.\d+\.(name|price|minutes)|contact\.hours\.(open|close)|booking\.button|brand\.primary)$")


class PrivacyError(ValueError):
    pass


def sector_of(bid):
    r = db.q("SELECT activity FROM businesses WHERE id=?", (bid,))
    return db.norm(r[0]["activity"]) if r else ""


def propose(agent, bid, path, value, why):
    js = json.dumps(value, ensure_ascii=False)
    same = db.q("SELECT status FROM learnings WHERE business_id=? AND path=? AND value=? AND scope='negocio'", (bid, path, js))
    if any(r["status"] in ("aprobada", "rechazada") for r in same):
        return None
    db.ex("DELETE FROM learnings WHERE business_id=? AND path=? AND scope='negocio' AND status='propuesta'", (bid, path))
    return db.ex("INSERT INTO learnings(agent,business_id,sector,path,value,why) VALUES(?,?,?,?,?,?)", (agent, bid, sector_of(bid), path, js, why))


def _has_client_data(text):
    n, d = db.norm(text), db.digits(text)
    for b in db.q("SELECT name,phone,email FROM businesses"):
        if (len(db.norm(b["name"])) >= 3 and db.norm(b["name"]) in n) or (len(db.digits(b["phone"])) >= 7 and db.digits(b["phone"]) in d) \
                or (b["email"] and b["email"].lower() in text.lower()):
            return True
    return False


def decide(lid, decision, promote=False):
    r = db.q("SELECT * FROM learnings WHERE id=? AND scope='negocio'", (lid,))
    if not r or decision not in ("aprobada", "rechazada"):
        raise ValueError("Aprendizaje no válido.")
    r = r[0]
    if decision == "aprobada" and promote:
        if not PROMOTABLE.match(r["path"]) or not r["sector"]:
            raise PrivacyError("Este ajuste es específico del negocio y no se puede compartir con el sector.")
        if _has_client_data(r["value"]):
            raise PrivacyError("Ese aprendizaje contiene datos de un cliente y no puede compartirse.")
        db.ex("DELETE FROM learnings WHERE scope='sector' AND sector=? AND path=?", (r["sector"], r["path"]))
        db.ex("INSERT INTO learnings(agent,sector,scope,path,value,why,status) VALUES(?,?,?,?,?,?,'aprobada')",
              (r["agent"], r["sector"], "sector", r["path"], r["value"], "Promovido por ti desde un negocio (sin datos del cliente)"))
    db.ex("UPDATE learnings SET status=? WHERE id=?", (decision, lid))


def applicable(bid, sector):
    rows = db.q("SELECT path,value,scope FROM learnings WHERE status='aprobada' AND ((scope='sector' AND sector=?) OR (scope='negocio' AND business_id=?)) ORDER BY scope='negocio', id", (sector, bid))
    return [(r["path"], json.loads(r["value"]), r["scope"]) for r in rows]


def listing():
    return db.q("SELECT l.id,l.agent,l.business_id,b.name AS business,l.sector,l.scope,l.path,l.value,l.why,l.status FROM learnings l "
                "LEFT JOIN businesses b ON b.id=l.business_id ORDER BY l.status='propuesta' DESC, l.id DESC")
