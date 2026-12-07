"""Agente Contratos: borrador de contrato de servicios (web con reservas + mantenimiento) con anexo de encargado
del tratamiento (art. 28 RGPD), en .docx editable. Plantilla orientativa: NO sustituye a un abogado.
Los campos pendientes salen resaltados en amarillo."""
import io
import re
import zipfile
from datetime import date, datetime
from xml.sax.saxutils import escape

from . import db, sitebuilder
from .asistente import MESES

AVISO = "BORRADOR ORIENTATIVO generado por Agente Bieleo. No sustituye el asesoramiento de un abogado: revísalo antes de firmarlo."


def proveedor():
    import json
    try:
        return json.loads(db.get_setting("proveedor") or "{}")
    except ValueError:
        return {}


def guardar_proveedor(d):
    import json
    db.set_setting("proveedor", json.dumps({k: str(d.get(k, "")).strip()[:200] for k in ("nombre", "nif", "domicilio", "email")}))


def _val(v, hueco):
    return v.strip() if v and str(v).strip() else "[%s]" % hueco


def clausulas(bid, p):
    b = db.q("SELECT * FROM businesses WHERE id=?", (bid,))[0]
    s = sitebuilder.get_site(bid)
    lg = s["content"]["legal"] if s else {"titular": b["name"], "nif": ""}
    pr = proveedor()
    hoy = date.today()
    precio, mant = _val(p.get("precio"), "precio acordado, sin IVA"), _val(p.get("mantenimiento"), "cuota mensual de mantenimiento, sin IVA")
    plazo, dur = _val(p.get("plazo_dias"), "días de plazo de entrega"), _val(p.get("duracion_meses"), "meses de duración del mantenimiento")
    prov = "%s, con NIF %s y domicilio en %s" % (_val(pr.get("nombre"), "tu nombre o razón social"), _val(pr.get("nif"), "tu NIF"), _val(pr.get("domicilio"), "tu domicilio"))
    cli = "%s, con NIF %s y domicilio en %s" % (_val(lg.get("titular") or b["name"], "titular del negocio"), _val(lg.get("nif"), "NIF/CIF del cliente"), _val(b["address"], "domicilio del cliente"))
    return [
        ("titulo", "CONTRATO DE PRESTACIÓN DE SERVICIOS DE DESARROLLO WEB Y MANTENIMIENTO"),
        ("aviso", AVISO),
        ("p", "En Barcelona, a %d de %s de %d." % (hoy.day, MESES[hoy.month - 1], hoy.year)),
        ("h", "REUNIDOS"),
        ("p", "De una parte, %s (en adelante, «el Proveedor»)." % prov),
        ("p", "De otra parte, %s (en adelante, «el Cliente»)." % cli),
        ("p", "Ambas partes se reconocen capacidad legal suficiente y acuerdan las siguientes cláusulas:"),
        ("h", "1. Objeto"),
        ("p", "El Proveedor diseñará, desarrollará y entregará al Cliente una página web con sistema de reserva de citas online conectado a su agenda, así como, en su caso, el servicio de mantenimiento descrito en la cláusula 5."),
        ("h", "2. Alcance y entregables"),
        ("p", "Se entregará: (a) una web adaptada a móvil con portada, servicios, galería, contacto y reserva de citas; (b) la configuración de la agenda de reservas; (c) una sesión de formación básica para modificar textos, precios, horarios y fotos. Cualquier trabajo adicional se presupuestará aparte y por escrito."),
        ("h", "3. Plazo de entrega y aceptación"),
        ("p", "El Proveedor entregará la web en un plazo de %s días desde que el Cliente aporte los contenidos necesarios (textos, precios, horarios, fotos autorizadas). El Cliente dispondrá de 10 días para comunicar por escrito los defectos; transcurrido ese plazo sin objeciones, la entrega se entenderá aceptada." % plazo),
        ("h", "4. Precio y forma de pago"),
        ("p", "El precio del desarrollo es de %s euros, más IVA. Se abonará [forma de pago: por ejemplo, 50 %% al inicio y 50 %% a la entrega] mediante transferencia bancaria. Las facturas impagadas devengarán los intereses previstos en la normativa de morosidad." % precio),
        ("h", "5. Mantenimiento"),
        ("p", "El mantenimiento incluye cambios menores de contenido, copias de seguridad y corrección de errores durante %s meses por una cuota de %s euros al mes, más IVA. Quedan excluidos los rediseños, nuevas funcionalidades y la incidencia causada por servicios de terceros." % (dur, mant)),
        ("h", "6. Obligaciones del Cliente"),
        ("p", "El Cliente aportará contenidos veraces y fotografías, logotipos y textos de los que tenga derechos o autorización, y responde de ellos frente a terceros. Las imágenes de bancos de imágenes o ilustrativas se señalarán como tales y respetarán sus licencias y créditos."),
        ("h", "7. Propiedad intelectual"),
        ("p", "Una vez pagado íntegramente el precio, el Cliente podrá usar la web y sus contenidos propios. El Proveedor conserva la titularidad de sus herramientas, plantillas y conocimientos previos, y los materiales de terceros mantienen sus licencias. El Proveedor podrá mencionar el trabajo como referencia salvo que el Cliente se oponga por escrito."),
        ("h", "8. Confidencialidad"),
        ("p", "Ambas partes mantendrán confidencial la información no pública a la que accedan por razón de este contrato, durante su vigencia y 2 años después."),
        ("h", "9. Protección de datos"),
        ("p", "Cada parte tratará los datos de contacto de la otra para ejecutar este contrato. Cuando la web gestione reservas, el Cliente será responsable del tratamiento de los datos de sus clientes y el Proveedor actuará como encargado del tratamiento conforme al Anexo I."),
        ("h", "10. Limitación de responsabilidad"),
        ("p", "El Proveedor no garantiza resultados comerciales ni la disponibilidad ininterrumpida de servicios de terceros (agenda, hosting, redes). Su responsabilidad total se limita al importe abonado en los 12 meses anteriores, salvo dolo o negligencia grave o lo que la ley no permita limitar."),
        ("h", "11. Duración y resolución"),
        ("p", "El contrato entra en vigor en la fecha indicada y dura hasta la entrega y aceptación de la web, y en su caso hasta el fin del mantenimiento. Cualquiera de las partes podrá resolverlo por incumplimiento grave de la otra, tras requerimiento escrito sin subsanar en 15 días. El mantenimiento podrá cancelarse con 30 días de preaviso."),
        ("h", "12. Ley aplicable y jurisdicción"),
        ("p", "Este contrato se rige por la ley española. Para cualquier controversia, las partes se someten a los juzgados y tribunales de Barcelona, salvo que la ley imponga otro fuero."),
        ("p", "Y en prueba de conformidad, firman por duplicado."),
        ("p", "Por el Proveedor: ______________________        Por el Cliente: ______________________"),
        ("h", "ANEXO I. CONTRATO DE ENCARGO DE TRATAMIENTO DE DATOS (art. 28 RGPD)"),
        ("p", "1. Objeto y duración. El Proveedor (encargado) tratará datos personales por cuenta del Cliente (responsable) únicamente para prestar el servicio de web y reservas, mientras dure el contrato."),
        ("p", "2. Naturaleza y finalidad. Alojamiento y gestión de las reservas y de los mensajes recibidos a través de la web y de los canales de atención conectados."),
        ("p", "3. Datos y personas afectadas. Nombre, teléfono, servicio y fecha de la cita, y el contenido de los mensajes, de los clientes del Cliente."),
        ("p", "4. Obligaciones del encargado. Tratar los datos solo siguiendo instrucciones documentadas del responsable; garantizar la confidencialidad de las personas autorizadas; aplicar medidas de seguridad adecuadas (art. 32 RGPD); no comunicar los datos a terceros salvo obligación legal; asistir al responsable en el ejercicio de derechos de los interesados; notificarle sin dilación indebida cualquier violación de seguridad; y poner a su disposición la información necesaria para demostrar el cumplimiento."),
        ("p", "5. Subencargados. El Cliente autoriza el uso de los siguientes proveedores: [indicar proveedores: hosting, Google Calendar u otros que se usen]. El Proveedor informará de cualquier cambio con antelación."),
        ("p", "6. Transferencias internacionales. No se realizarán fuera del Espacio Económico Europeo sin las garantías del RGPD; el Cliente es informado de que algunos subencargados pueden tratar datos fuera de él con garantías adecuadas [revisar según proveedores]."),
        ("p", "7. Fin del encargo. Terminado el servicio, el Proveedor devolverá o suprimirá los datos a elección del Cliente y eliminará las copias existentes, salvo obligación legal de conservación."),
    ]


def _runs(texto, base):
    out = []
    for parte in re.split(r"(\[[^\]]+\])", texto):
        if not parte:
            continue
        hl = "<w:highlight w:val=\"yellow\"/>" if parte.startswith("[") and parte.endswith("]") else ""
        out.append('<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>%s%s</w:rPr><w:t xml:space="preserve">%s</w:t></w:r>' % (base, hl, escape(parte)))
    return "".join(out)


def docx_bytes(parrafos):
    estilos = {"titulo": ('<w:b/><w:sz w:val="30"/>', '<w:jc w:val="center"/><w:spacing w:after="240"/>'),
               "h": ('<w:b/><w:sz w:val="24"/>', '<w:keepNext/><w:spacing w:before="240" w:after="80"/>'),
               "aviso": ('<w:i/><w:sz w:val="20"/>', '<w:jc w:val="center"/><w:spacing w:after="240"/>'),
               "p": ('<w:sz w:val="22"/>', '<w:jc w:val="both"/><w:spacing w:after="120"/>')}
    cuerpo = "".join("<w:p><w:pPr>%s</w:pPr>%s</w:p>" % (estilos[t][1], _runs(x, estilos[t][0])) for t, x in parrafos)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>%s'
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1417" w:right="1417" w:bottom="1417" w:left="1417" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>' % cuerpo)
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
    return buf.getvalue()


def generar(bid, p):
    datos = docx_bytes(clausulas(bid, p))
    d = db.DATA / "contratos" / str(bid)
    d.mkdir(parents=True, exist_ok=True)
    nombre = "contrato-%s.docx" % datetime.now().strftime("%Y%m%d-%H%M%S")
    (d / nombre).write_bytes(datos)
    db.add_note(bid, {"kind": "nota", "text": "Contrato en borrador generado (%s). Revisar los campos amarillos y, mejor, con un abogado." % nombre})
    db.log("contratos", "Borrador de contrato", "hecha", nombre, bid)
    return nombre, datos


def archivos(bid):
    d = db.DATA / "contratos" / str(bid)
    return sorted((x.name for x in d.glob("*.docx")), reverse=True) if d.exists() else []


def leer(bid, nombre):
    p = (db.DATA / "contratos" / str(bid) / nombre).resolve()
    if p.parent != (db.DATA / "contratos" / str(bid)).resolve() or not p.is_file():
        raise LookupError("Contrato no encontrado.")
    return p.read_bytes()
