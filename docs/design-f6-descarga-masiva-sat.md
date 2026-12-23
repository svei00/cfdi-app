# F6 — Descarga masiva del SAT (2026-12-22)

Bajar los CFDI emitidos y recibidos con el **Web Service oficial del SAT**
(descarga masiva v1.5) y guardarlos en la bóveda. Código en
`src/cfdi_app/sat_descarga/` (capa aislada, sin Qt), `src/cfdi_app/clientes/`
(catálogo y contraseñas, sin Qt) y en `ui/`: `clientes_page.py`, `cliente_form.py`,
`descarga_page.py` y `selector_periodo.py`.

## Decisiones

| # | Decisión | Razón |
|---|---|---|
| D66 | **Solo e.firma por Web Service; sin CIEC ni portal.** Cambia el orden «CIEC primero» de la fila F6 | El portal corta en 500 CFDI por consulta y pide CAPTCHA. El servicio entrega hasta 200 mil por solicitud, sin navegador, y sirve igual para 5 que para 50 mil. No existe versión con CIEC |
| D67 | **Se archiva por fecha de EMISIÓN**, no de timbrado como decía D21/F3 | En la bóveda real, los 41 CFDI de la muestra cuya emisión y timbrado caen en meses distintos están TODOS en el mes de emisión; el SAT también filtra por emisión |
| D68 | **La contraseña no se guarda.** Abre la llave en el equipo y se descarta; la llave vive en memoria hasta cerrar la app. En disco quedan solo las rutas del .cer/.key y la fecha de autorización por RFC | ROADMAP §2.2 |
| D69 | **Una solicitud por mes y dirección**, anotada en `descargas_sat.sqlite`. Se revisa sola cada 2 minutos y se retoma al reabrir la app | El SAT tarda de minutos a 72 horas. Así un mes que falla no arrastra a los demás |
| D70 | **Nunca sobrescribe ni duplica.** Si el UUID ya está en cualquier mes de esa dirección (o dentro de un ZIP) se deja como está. Las carpetas se crean solo al guardar | La bóveda se comparte con MiAdminXML |

## Clientes y pantalla nueva (diseño aprobado por el dueño, 2026-12-22)

| # | Decisión | Razón |
|---|---|---|
| D71 | **Clientes es una pantalla aparte.** Alta con el .cer y el .key donde estén (solo se recuerdan las rutas). Los RFC con carpeta en la bóveda aparecen solos | Pedido del dueño; no saturar la descarga |
| D72 | **La CIEC se guarda cifrada (DPAPI de Windows)** y no se usa para descargar. La contraseña de la e.firma no se guarda; excepción de programador: `"recordar_efirma": true` en `settings.json`, cifrada igual. Al apagarla se borran las guardadas | Amplía D68 |
| D73 | **Se elige año, meses o días de un mes, o «Todo de golpe»** (seis años atrás). Una solicitud por periodo y dirección; si el SAT contesta que son demasiados (5003) se divide sola: año en meses, mes en quincenas. «Todo de golpe» pasa por `settings.get_descarga_total_enabled()`, el único punto para cobrarlo después | Reemplaza «una por mes» de D69 |
| D74 | **Lo pedido se anota antes de mandarlo.** Un corte de red o cerrar la app no pierde nada; un rechazo queda visible. Pueden quedar varias e.firmas abiertas hasta cerrar la app | Con «todo de golpe» son 14 solicitudes |

La pantalla anterior sigue en `ui/descarga_anterior.py` (menú Bóveda > «Usar la
pantalla anterior de descarga», aplica al reabrir) hasta que el dueño apruebe la nueva.

## Límites del SAT que el código ya maneja

- **Recibidas: solo XML vigentes.** El SAT rechaza pedir XML recibidos cancelados.
  Emitidas sí trae vigentes y cancelados.
- Dos solicitudes de por vida con parámetros idénticos (código 5002): al repetir un
  mes se mueve el final unos segundos (en meses cerrados, siempre hacia adelante).
- Cada paquete se puede bajar dos veces y vence a las 72 horas: el ZIP se guarda en
  `PaquetesSAT/` antes de abrirlo y se borra cuando todo quedó archivado.
- Hasta seis años atrás. Las fechas van en hora del centro.
- Solicitar y descargar no se reintentan solos: un reintento ciego gasta un intento.

## Verificado y pendiente

- Los cuatro mensajes firmados son idénticos a los de referencia de phpcfdi usando la
  e.firma pública de pruebas del SAT.
- El servicio real entregó token con ese certificado; al verificar un folio lo rechaza
  (305), lo esperado para un certificado de pruebas.
  Pedir Emitidas y Recibidas con ese certificado también contesta 305, así que el
  SAT entiende ambos mensajes.
- Límite conocido: solo se revisan los clientes con la e.firma abierta; los demás
  quedan «En pausa» con la fecha límite a la vista (lo preparado vence a las 72 horas).
- Un rango de días no puede cruzar de un mes a otro: se piden los dos meses.
- Línea de avance en la tarjeta de solicitudes: paso en curso con barra, y entre
  revisiones «N de M solicitudes terminadas» con cuenta regresiva.
- **Pendiente: una descarga real con la e.firma del dueño.** Empezar con un mes que ya
  esté completo en la bóveda: debe decir «0 nuevos, N ya estaban».

## Después

- **Metadata del SAT:** la misma API entrega la lista de TODOS los CFDI, cancelados
  incluidos, con fecha de cancelación. Cubriría las recibidas canceladas y la columna
  `FechaCancelacion` del CSV, que hoy solo se llena a mano.
- Retenciones: el SAT las sirve en otros endpoints, con el mismo protocolo.
