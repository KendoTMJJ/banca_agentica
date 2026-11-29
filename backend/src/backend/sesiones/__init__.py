"""Módulo de sesiones: identidad, sesiones por dispositivo y delegación de Belo.

Diseñado como un servicio aparte (el ``SessionsService`` de NestJS), para poder extraerlo a su propio
despliegue: el resto del backend solo usa ``api.autorizar`` (la dependencia de FastAPI),
``servicio.token_belo`` y ``servicio.usuarios_para_vigias``.

Flujo:
1. El frontend hace el login con Belo (OAuth + PKCE, en el navegador).
2. Manda los tokens de Belo a ``POST /sesion`` con su ``dispositivo_id``.
3. Aquí se confirma el token con Belo, se registra el usuario y la sesión del dispositivo, y se guarda
   cifrado el refresh token de Belo (la delegación con la que los vigías actúan por la persona).
4. Se devuelve un JWT propio (RS256, corto) y un token de renovación. El frontend descarta los de Belo.
5. Cada petición trae ese JWT; ``autorizar`` lo verifica, mira que la sesión siga vigente y fija el
   usuario en ``backend.contexto``: desde ahí todo lee y escribe en SU carpeta de datos.
"""
