# Agente Bieleo

Aplicación local para descubrir negocios de Barcelona, gestionar sus fichas y coordinar agentes que preparan webs, creatividades y borradores de atención.

## Inicio rápido

1. En Windows, abre `iniciar.bat`. En otros sistemas, ejecuta `python3 run.py`.
2. Abre <http://127.0.0.1:8765> si no aparece el navegador.
3. Consulta [ACTUALIZACION.md](ACTUALIZACION.md) para probar la búsqueda, la ficha y **Actualizar afectados**.

Pruebas: `python -m unittest discover -s tests -t .`.

`data/` contiene datos locales y no debe subirse al repositorio, excepto el paquete abierto de Overture, que incluye sus licencias y atribución. No subas claves, bases de datos, fichas de clientes ni archivos de configuración privados.
