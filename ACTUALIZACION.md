# Agente Bieleo · Límites del Radar, buscador y coordinación

## Windows, sin tocar tu instalación anterior
1. Cierra la aplicación anterior. Descomprime este ZIP en una carpeta nueva.
2. Si quieres conservar tus negocios, copia el contenido de la carpeta `data` de la instalación anterior a la carpeta `data` de la nueva. Conserva el subdirectorio `overture` del ZIP. No borres la instalación anterior.
3. Ejecuta `iniciar.bat`. En **Oficina → Buscador → Overture Places**, pulsa **Importar Overture**. La descarga de noviembre de 2026 ya viene en `data/overture`. No hace falta descomprimir ese ZIP interno. Para actualizar los datos luego, coloca allí el CSV o el nuevo ZIP y vuelve a importar.
4. En **Radar**, marca **Overture**. Puedes desmarcar otras fuentes para probarla sola. La búsqueda de Toda Barcelona no necesita Internet una vez importado. Los barrios y distritos del desplegable usan límites oficiales incluidos en el programa, incluso sin Internet. El GeoJSON original no hace falta para esta instalación.
5. Pulsa un resultado y usa **Completar ficha**. Para una revisión automática, introduce su web propia. Las plataformas de reservas se consultan desde enlaces de búsqueda y se documentan a mano. Si guardas primero un borrador en el Radar, se guarda finalmente cuando añades el negocio al CRM. También se puede revisar un negocio guardado desde su ficha.

La lectura automática busca enlaces de cita y datos publicados en la página (por ejemplo, horarios y servicios estructurados). No lee catálogos de Booksy/Fresha/Treatwell, no inicia reservas y no deduce que no haya web o reservas. La revisión guardada no sustituye los campos que ya tienes en el CRM.

Los 136.892 registros de Overture son puntos de interés, no solo comercios. Se omiten los lugares marcados como cerrados temporal o permanentemente. La procedencia y las licencias van en el ZIP de datos.


## Buscar alrededor de un punto
1. En Radar, selecciona la actividad y las fuentes.
2. Pulsa **Marcar punto en el mapa** y haz clic en el lugar (no hace falta seleccionar un marcador existente). La rueda amplía el mapa y arrastrar no cambia el punto.
3. Elige un radio de 250 m a 5 km y pulsa **Buscar alrededor**. Solo aparecen fichas con coordenadas dentro del círculo, con su distancia. **Quitar punto** vuelve al filtro por barrio.
4. Si necesitas mover el mapa por teclado, enfócalo y usa las flechas. En modo marcar punto, pulsa Enter para seleccionar el centro de la vista.

Se retiraron de la interfaz los dos censos y Foursquare. No se borran negocios guardados en el CRM, archivos ni ajustes previos. Puedes buscar alrededor de un punto con Overture sin conexión tras importarlo; el fondo del mapa y las consultas de OpenStreetMap sí necesitan Internet.

## Semáforo de oportunidades
El Radar clasifica cada ficha usando lo que ya se comprobó. Verde = varias necesidades observadas (por ejemplo, no se localizó web propia y la ficha consultada solo ofrece citas por teléfono). Amarillo = una oportunidad. Rojo = web propia y enlace de reservas localizados. Gris = faltan datos para decidir. No se clasifica la calidad general del negocio ni se deduce que no tenga web porque su fuente no la traiga.
- Puedes filtrar por prioridad u ordenar por prioridad y distancia. Un aro oscuro indica que el negocio está en tu CRM, sea del color que sea.
- **Revisar hasta 5 webs** consulta webs propias visibles, cuando lo pides, sin descargar perfiles de Booksy, Fresha ni otras plataformas. La revisión de una página es parcial y no se hace ninguna reserva. Si una web no carga, no se marca como ausente.
- **Completar ficha** permite registrar por separado el estado de la web y de las reservas, con fuente y fecha. Tus revisiones del CRM tienen prioridad sobre la revisión automática.

## De la búsqueda a la demo privada
1. Busca por actividad y barrio o radio. Selecciona filas o pulsa **Revisión de una zona → Seleccionar hasta 20 visibles** y luego **Revisar selección**.
2. El lote sigue mientras usas la aplicación. Puedes pausarlo y reanudarlo sin repetir las fichas terminadas; si cierras la app durante el trabajo, vuelve al Radar y pulsa **Reanudar**. No consulta directorios de reservas ni envía mensajes. Los resultados sin sitio propio o que no respondan quedan para revisión manual.
3. **Qué ofrecer** aparece en Radar. Si guardas el negocio en el CRM, podrás corregir esa recomendación. Deja tu texto vacío para recuperar la sugerencia automática.
4. En la ficha, usa **Preparar demo**. Toma servicios de la revisión guardada y conserva un enlace de reserva localizado si lo hay; no crea citas ni cambia la agenda. Puedes editarla, abrir una vista local y descargar el HTML. No sustituye a la web que ya tuvieses preparada.

## Herramientas creativas y consola manual
- **Oficina → Webs → 8B:** solicita un borrador de demostración por sector. La app solo manda texto genérico, no datos de clientes. La vista externa puede abrirse con su enlace; no publiques ni lo compartas sin revisarlo.
- **Oficina → Imágenes o Publicidad → Openverse:** busca fotos por tema con su licencia, autor y página de origen. Comprueba el original antes de usarlo, conserva la atribución y no copies fotos de fichas de reservas.
- **Oficina → Vídeo → FFmpeg:** instala FFmpeg y ffprobe en tu PC si aún no los tienes (la app no los instala). Coloca clips o SRT en la carpeta que indica la herramienta. Puedes recortar, exportar en vertical o añadir subtítulos. El archivo original no se modifica.
- **Conexiones → IA con tokens · solo uso manual:** la conexión no se asigna a un agente, ni aparece en su lista. Guarda tu propia clave solo en esta pantalla. Pega lo que quieras enviar, revisa el destino y confirma cada consulta. Solo se hace un envío y no hay reintentos automáticos. Guardar la clave o revisar el texto antes de confirmar no llama al proveedor.
- Los agentes siguen usando sus reglas, plantillas e IA local. Las conexiones antiguas a modelos en la nube se conservan, pero ya no se ejecutan desde el flujo de los agentes. Este control no cambia los permisos independientes de Google Calendar ni WhatsApp.
- La app no compra ni recarga saldo. Si solo quieres usar saldo prepagado, revisa antes las condiciones y la recarga automática en tu proveedor.

## Sucursales, enlaces candidatos y exportación final
- **Radar y CRM:** compartir nombre o teléfono no identifica una sucursal. Si las direcciones contradicen el resultado, revisa la ficha antes de vincularla.
- **Buscar web y reservas:** desde un resultado o la ficha, el Buscador muestra candidatos y pistas sobre la dirección. No guarda nada como verificado. Un enlace en un directorio no prueba que ese negocio tenga web propia; una ficha que muestre solo teléfono no descarta otros canales.
- **Revisión de una zona:** activa **Buscar candidatos si no consta web** para que el lote también revise los negocios sin web registrada. Sin SearXNG, solo contrasta el archivo local y ofrece un enlace de búsqueda manual. Para ampliar a Internet puedes abrir Docker Desktop y ejecutar el nuevo `Activar-Busqueda-Web.cmd`. Luego guarda el puerto 8878 desde **Oficina → Buscador → Búsqueda de webs candidatas**. Si ya tienes un SearXNG local en ese puerto, reutilízalo en vez de arrancar otro. Consulta `BUSCADOR_LOCAL.md`.
- **Exportar web:** el borrador se descarga identificado como tal. Solo se puede descargar una versión final después de confirmar servicios, precios, horario y datos de contacto de esa versión. La web final no exporta la agenda simulada: se elige no ofrecer reservas o usar el enlace público confirmado en la ficha. Las citas de prueba siguen solo dentro de la app.

## Cobertura del Radar y encargos de los agentes
- **Radar → Buscar:** la lista se divide en páginas y los filtros se aplican sobre todos los resultados de esa búsqueda. El mapa muestra los de la página actual. Abre **Ver cobertura por fuente** para saber qué se consultó, qué no devolvió resultados y qué parte no pudo comprobarse. El total no equivale a todos los comercios de la zona.
- **Negocio → Revisión de la ficha pública → Ficha en Google Maps:** la búsqueda se prepara con el nombre y la dirección de la sucursal. En Maps comprueba calle y número, copia la dirección completa de la ficha desde el navegador y confírmala en la app. Guardar la referencia no importa información de Maps, no usa Places API y no necesita una clave. Más información: https://developers.google.com/maps/documentation/urls/get-started
- Para pasar datos de trabajo a los agentes, usa **Completar ficha**. Conserva la web original o selecciona **Datos facilitados por el negocio** si te los dio el propio comercio. Guarda solo lo comprobado de esa sucursal, no reseñas, fotos ni contenidos de Google Maps.
- **Ficha → Web con reservas:** abre **Qué recibió y qué entrega** para ver fuentes, entregas y pendientes de cada paso. Falta un teléfono o un horario real: el borrador puede avanzar, pero no se presume que esté listo para publicar. Para generar otro borrador con los datos que acabas de guardar, vuelve a pedir la web cuando termine el encargo actual. Se conserva el historial del editor.
- **Reanudar** retoma los pasos pendientes de un encargo después de corregir el problema. No habilita reservas reales, no publica y no utiliza tus tokens privados.

## Localizar un negocio que no aparece
- En **Radar → ¿No encuentras un negocio?**, escribe su nombre. Añade calle y número para distinguir sucursales. La búsqueda consulta el CRM, Overture (si está importado) y las listas locales pegadas o importadas, sin limitar por barrio o actividad. No consulta OpenStreetMap en directo.
- Si una ficha coincide en calle y número pero está en otro sector, el resultado lo indica. Si la dirección no cuadra, no se toma por el mismo local. No encontrarlo significa que no apareció con ese nombre en las fuentes consultadas, no que el negocio esté cerrado.
- Puedes abrir la ficha provisional si es un candidato local utilizable o comprobar la búsqueda en Google Maps. No se guarda nada por buscar; si decides añadir una ficha provisional al CRM se conserva su sector identificado, no el que estuvieras buscando.
- El **límite oficial** que ves en el Radar se basa en los 73 barrios y 10 distritos del Ajuntament (también se aplica a Toda Barcelona). Cuenta la posición del marcador; si una ficha no tiene coordenadas, no se puede situar dentro. La consulta puntual por nombre sigue mostrando fichas de fuera de la zona y las señala cuando su posición consta en los datos.
- [Fuente y aviso de reutilización](bieleo/recursos/LIMITES-BARCELONA.md). Los límites vienen en el programa; no requieren instalar mapas ni depender de un geocodificador al buscar en las zonas del desplegable.

## Actualizar afectados, sin rehacer tus borradores
1. Guarda un cambio de horarios, servicios/precios o enlace de reservas en **Negocios → abre la ficha → Completar ficha**.
2. Pulsa **Actualizar afectados** en esa ficha. Verás el antes y el después y qué partes de Webs, Publicidad, Vídeo y Atención al cliente necesitan revisión. Marca solo los grupos que quieras aplicar.
3. Las partes editadas a mano se mantienen. Si hay un conflicto, la propuesta lo indica y tras la confirmación queda una nota de revisión en el CRM. Titulares, fotos, estilo, duración de escenas y preguntas frecuentes personalizadas no se regeneran. La web actualizada conserva su historial de versiones; antes de exportarla como final hay que revisar de nuevo sus datos.
4. Las respuestas nuevas se prueban en el **Simulador**. La actualización no activa WhatsApp, no publica, no crea reservas y no llama ni a Ollama ni a un proveedor de pago. Si ya hay un asistente en un canal real, no se pasa el nuevo enlace de reserva automáticamente; un enlace que cambió se deja de ofrecer hasta revisar y volver a activar el canal por separado.

## Nueva presentación de la web y de la demo privada

- **Negocios → abre la ficha → Preparar demo → Vista privada**: portada con diseño del sector, servicios y contacto. Sin servicios verificados, muestra ideas marcadas para revisión. Si ya hay una foto autorizada subida para ese negocio, se incluye también al descargar la demo.
- **Web con reservas → vista previa** aplica el diseño nuevo a las webs ya guardadas sin modificar su contenido. Las fotos y la galería se muestran cuando existen. Sin imágenes, la portada usa un diseño gráfico y no simula fotos del local. Para descargas antiguas, exporta de nuevo.
- Siguen siendo páginas locales hasta que decidas publicarlas. La descarga final no incluye servicios de ejemplo ni la agenda de prueba.

## Presentación con imágenes desde el principio

- En **Negocios → Demo privada de Webs → Vista privada** se muestran una portada y tres imágenes de galería. Puedes añadir fotos autorizadas desde la propia ficha y descargar el HTML con las imágenes dentro. La demo prioriza esas fotos y no consulta ningún servicio externo.
- Peluquerías y barberías: la app incluye cuatro imágenes fotográficas de inspiración generadas por IA. Se marcan como ilustrativas y **no** representan el local ni trabajos reales. Los demás sectores usan fotos autorizadas si se suben e ilustraciones del sector cuando faltan. Para propuestas de venta, revisa y sustituye los recursos ilustrativos según el caso.
- Los nuevos encargos de Webs también reciben ese material. Las webs editadas anteriormente no se sobrescriben.

## Diseñar con 8B desde una ficha

1. **Negocios → abre el negocio → Web con reservas → Diseñar con 8B**. Puedes elegir una muestra genérica o usar el nombre público y los servicios verificados guardados en Completar ficha.
2. Pulsa **Revisar qué se enviará**. Solo después de que marques y pulses **Generar propuesta con 8B** la app envía los datos que has podido revisar. No se envían fotos, contactos, dirección, notas, claves ni reservas. La conexión no usa tokens y no publica nada en tu dominio.
3. La vista y el HTML de 8B quedan vinculados como propuesta alternativa, sin cambiar ni sustituir la web local. Cualquiera con el enlace temporal puede abrirla. Revisa textos, imágenes y enlaces antes de enseñar el borrador a un negocio.
4. El conector de 8B usa imágenes de referencia; no admite adjuntar tus fotos. Usa **Demo privada de Webs → Añadir fotos a la presentación** para ver tu material propio o incorpora las fotos autorizadas después en el HTML de 8B. Si 8B no responde, puedes seguir con la demo local sin repetir el envío.

[Documentación y condiciones de 8B](https://8b.com/mcp/).
