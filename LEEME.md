# Agente Bieleo · Radar con búsqueda por radio

Consulta [ACTUALIZACION.md](ACTUALIZACION.md) para probar la versión actual. Las instrucciones de fases previas de abajo se conservan como referencia histórica.

# Agente Bieleo – Fase 5 (nuevas fuentes del Buscador: Diputació de Barcelona y Foursquare)

Se conserva tu diseño visual (retratos de agentes, nuevo estilo): todo lo nuevo se ha añadido sobre tu `index.html`.

## Cómo probarlo en Windows
1. `iniciar.bat` → http://127.0.0.1:8765. Tus datos anteriores se conservan.
2. **Oficina → Buscador** (su pantalla): ahí están las tarjetas de **Foursquare Places** y del **Censo de la Diputació**, además de tus fuentes propias.
3. **Radar**: nuevo selector de **Municipio** (Barcelona + los que traiga el censo de la Diputació) y casillas para cada fuente.
4. Tests: `py -m unittest discover -s tests -t .` (69 pruebas).

## Censo de actividades de la Diputació de Barcelona (GIA)
- Datos abiertos (CC BY 4.0) de los **municipios de la provincia que usan la aplicación GIA y han autorizado publicarlos**; cada ayuntamiento los mantiene.
- Descarga el CSV desde dadesobertes.diba.cat, cópialo a `data\diba\` e impórtalo (las columnas se detectan y puedes corregirlas).
- No trae teléfono ni web. Los resultados se marcan «sin comprobar» y con aviso de que pueden estar desactualizados.
- **No he podido comprobar si la ciudad de Barcelona está incluida** ni los nombres reales de las columnas del CSV: el selector de municipios y la pantalla de mapeo te lo dirán.

## Foursquare Places
- De **pago tras una prueba gratuita limitada**; necesitas tu propia «Service API key». Se guarda cifrada.
- Con el plan de pago por uso, Foursquare **no permite guardar sus datos** (solo el identificador del lugar): se consulta en vivo, sin caché; al «Añadir al CRM» se guarda solo su identificador y lo que escribas tú.
  Si tienes un acuerdo que lo permite, hay una casilla para guardar todo. Siempre se cita como fuente.
- **Tope mensual de llamadas** que fijas tú (por defecto 200): al llegar, la app deja de consultar. Cada búsqueda usa 1-2 llamadas.
- Si el mismo negocio sale en otra fuente, no se mezclan datos: solo se anota «también en Foursquare».

## Sin probar contra el servicio real
Foursquare, el CSV de la Diputació y Open Data BCN no se pudieron contactar desde el entorno de desarrollo: se probó con respuestas simuladas siguiendo la documentación. Prueba y cuéntame qué falla.
