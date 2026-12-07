# Límites oficiales de Barcelona

Datos: Ajuntament de Barcelona / GeoBCN, **Unitats administratives de la ciutat de Barcelona**, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.es). [Ficha de datos abiertos](https://datos.gob.es/es/catalogo/l01080193-unidades-administrativas-de-la-ciudad-de-barcelona) y [documentación municipal del servicio](https://geoportal.barcelona.cat/geoBCN/doc/rest/API.aspx).

Origen directo (descargado el 06-12-2026; no se presupone que sea la fecha de edición):
- [73 barrios](https://geoportal.barcelona.cat/geoBCN/serveis/territori/barris/?out_proj=EPSG%3A4326&geometria=true). SHA-256 respuesta: `928ccd9816872a88372066680eecaea4f31d9ecd085127e39097586f2785f7d7`.
- [10 distritos](https://geoportal.barcelona.cat/geoBCN/serveis/territori/districtes/?out_proj=EPSG%3A4326&geometria=true). SHA-256 respuesta: `8580da0db62ead8ee000be33f1cf916cd9ec4ea89b74f0a08f1fde0db7c8c258`.

Conversión: se conserva cada vértice, código y nombre originales; se empaqueta en una FeatureCollection RFC 7946. GeoBCN conserva en su subobjeto un `proj` incongruente pero devuelve longitud/latitud WGS84 al solicitar `out_proj=EPSG:4326` (verificada extensión y orden). «Toda Barcelona» comprueba la pertenencia a cualquiera de los diez distritos. No se simplifican las geometrías; un punto sobre un límite compartido entra en ambos ámbitos. No hay petición a GeoBCN durante búsquedas.

El rectángulo solo reduce candidatos de las fuentes. La decisión final usa las coordenadas del marcador dentro del polígono; no valora el contorno físico de un negocio. Un límite correcto no garantiza la cobertura, la exactitud ni la vigencia de los negocios de cada fuente.
