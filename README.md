# finanzapp-webapp

WebApp de FinanzApp (Flask + Flask-Login + PostgreSQL + Bootstrap 5 + Chart.js). Maneja usuarios, inicio de sesión y la interfaz; consume la API `finanzapp-api` por la red interna de Docker.

| Ruta | Caso de uso |
|---|---|
| /registro | CU-01 Registrarse |
| /login, /logout | CU-02 Iniciar sesión |
| /movimientos/nuevo | CU-03 Registrar movimiento |
| /movimientos, /movimientos/{id}/editar, /movimientos/{id}/eliminar | CU-04 Consultar y editar movimientos |
| /presupuestos | CU-05 Definir presupuesto |
| /panel | CU-06 Ver panel financiero (Chart.js) |

Las contraseñas se guardan con hash (werkzeug.security). El `usuario_id` que se envía a la API se toma de la sesión autenticada (`current_user.id`). Se despliega desde el repositorio `finanzapp-deploy`.
