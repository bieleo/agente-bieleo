# Buscador web local (opcional)

Sin SearXNG, la app aprovecha los enlaces que tenga el **Overture importado** y ofrece **Buscar manualmente**. Eso no es una búsqueda web en segundo plano: sin pistas, la comprobación queda pendiente.

Si ya tienes un SearXNG local funcionando, puedes reutilizar **esa misma** instancia, normalmente en el puerto **8878**. No instales ni arranques otra en el mismo puerto.

## Si ya tienes SearXNG en tu equipo

El punto de conexión de la app es fijo: `http://127.0.0.1:PUERTO/search`. Añade `json` en la lista de formatos de `settings.yml` y reinicia **tu** SearXNG:

```yaml
search:
  formats:
    - html
    - json
```

Antes de guardar el puerto en la app, abre en tu navegador `http://127.0.0.1:8878/search?q=Barcelona&format=json`, cambiando el puerto si procede. Debe devolver JSON, no la pantalla visual ni un error 403.

## Si no tienes SearXNG en Windows

1. Si quieres activar la búsqueda automática, usa [Docker Desktop oficial para Windows](https://docs.docker.com/desktop/setup/install/windows-install/) con contenedores Linux. Comprueba con `docker version` que **Server / Engine** marca **28 o posterior**; en versiones anteriores el puerto publicado a localhost podía ser visible desde la red local.
2. Abre Docker Desktop y ejecuta `Activar-Busqueda-Web.cmd`. Prepara una configuración local con salida JSON y arranca el [contenedor oficial de SearXNG](https://docs.searxng.org/admin/installation-docker.html) en `127.0.0.1:8878`. En el primer arranque Docker descarga la imagen. No expongas el puerto fuera de tu PC. Comprueba después la URL de prueba.
3. Guarda **8878** (u otro puerto propio) en la configuración de búsqueda de la app. Lo puedes desactivar en cualquier momento.

Solo se envían nombre y dirección públicos del negocio a los motores habilitados en SearXNG. Agente Bieleo no abre automáticamente los enlaces encontrados, no los confirma, no reserva y no cambia la ficha al buscarlos.

Fuentes: [API de búsqueda y formatos](https://docs.searxng.org/dev/search_api.html), [puertos locales de Docker](https://docs.docker.com/engine/network/port-publishing/).
