# Avisos de vencimiento de la e.firma

## Cómo se activan

La franja en **Inicio** y el color en **Clientes** no requieren nada. Lo demás se
configura en **Clientes → Avisos…** (o menú **Bóveda → Avisos de e.firma…**).

1. **Sin abrir la app:** marca *Revisar todos los días* y elige la hora. Se crea
   la tarea de Windows «CFDI-app avisos e.firma».
2. **Notificación:** marca *Mostrar notificación de Windows* y usa **Probar**.
3. **Correo:** escribe tu correo en *Avisarme a* y una contraseña de aplicación
   (con Gmail se crea en <https://myaccount.google.com/apppasswords>, con la
   verificación en dos pasos activa). Usa **Probar envío** y **Guardar**.
4. **A un cliente:** edítalo en Clientes, marca *Avisar también a este cliente* y
   escribe su correo. **Ver el correo** muestra lo que le llegará.
5. **Calendario:** **Guardar calendario (.ics)…** e impórtalo en Google Calendar
   u Outlook. Repítelo al agregar o renovar una e.firma.

Para probar la tarea sin esperar a la hora (en PowerShell):
`Start-ScheduledTask -TaskName 'CFDI-app avisos e.firma'`

Para apagar todo, desmarca *Revisar todos los días* y guarda.

## Reglas

- Anticipación de fábrica: 5, 3, 2 y 1 meses, y 15 días (se puede cambiar).
- Cada aviso sale una vez por canal. Si la PC estuvo apagada semanas, sale solo
  el más urgente.
- Ya vencida: a ti una vez al mes; al cliente, una sola vez.
- **Enterado** (en Clientes) calla ese cliente hasta el siguiente aviso.
- Al renovar, la fecha se relee del `.cer` y los avisos empiezan de nuevo. Si el
  nuevo certificado está en otra ruta, elígelo al editar el cliente.
- Un correo que no sale se reintenta en la siguiente revisión; la ventana de
  Avisos muestra el motivo.

## Límites

- Notificación y correo necesitan la PC encendida y la sesión de Windows
  iniciada. Con la PC apagada solo avisa el calendario.
- Guardar la contraseña, la tarea y la notificación son solo para Windows.

## Decisiones (2026-12-22)

| # | Decisión |
|---|----------|
| D80 | Anticipación configurable; de fábrica 5, 3, 2 y 1 meses y 15 días |
| D81 | Cuatro canales: app, notificación, correo y `.ics`. Los que mandan algo salen apagados |
| D82 | Correo por SMTP con la cuenta del usuario (como `leyes-mx`), contraseña cifrada con DPAPI. Nada de cuentas propias en el código |
| D83 | Aviso al cliente dueño de la e.firma: opcional y cliente por cliente, apagado de fábrica |
| D84 | Vencida: aviso mensual al usuario hasta renovar; botón Enterado |
| D85 | Tarea programada diaria con `--avisos`; sin servicio en la nube |

Código en `src/cfdi_app/avisos/` y `ui/avisos_dialog.py`; pruebas en
`tests/test_f6_avisos.py`.
