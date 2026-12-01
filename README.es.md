<div align="center">

<img src="assets/logo.svg" width="112" alt="sesuite-mcp">

# sesuite-mcp

[Português](README.md) · [English](README.en.md) · **Español**

**Servidor MCP para crear formularios, procesos y workflows en SoftExpert SE Suite desde un agente de IA.**

[![Release](https://img.shields.io/github/v/release/brayanspagnol/sesuite-mcp?label=release)](https://github.com/brayanspagnol/sesuite-mcp/releases)
[![Licencia: MIT](https://img.shields.io/badge/licencia-MIT-2ea44f.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg?logo=python&logoColor=white)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/MCP-servidor-4338ca.svg)](https://modelcontextprotocol.io)
[![Plataformas](https://img.shields.io/badge/plataformas-Linux%20%7C%20macOS%20%7C%20Windows-0f766e.svg)](#instalación)
[![SE Suite](https://img.shields.io/badge/SE%20Suite-2.2.x-f59e0b.svg)](#compatibilidad)
[![Estado](https://img.shields.io/badge/estado-en%20desarrollo-orange.svg)](#hoja-de-ruta)

[Funcionalidades](#funcionalidades) ·
[Cómo funciona](#cómo-funciona) ·
[Instalación](#instalación) ·
[Herramientas](#herramientas) ·
[Integración REST](#integración-rest-n8n-y-otros-servicios) ·
[Ejemplo](#ejemplo-un-ticket-completo) ·
[Hoja de ruta](#hoja-de-ruta)

</div>

---

Describe lo que necesitas en lenguaje natural ("un proceso de tickets con triaje, atención y validación,
con opción de devolver y cancelar") y el agente arma el formulario y el proceso, los publica en SE Suite,
inicia el workflow y lo documenta todo.

## Funcionalidades

- **Formularios**: genera la tabla, los campos y el layout con el patrón de los formularios grandes de SE
  (encabezado con logo, cuadrícula de 12 columnas, subgrupos, notas, área auxiliar oculta y tema visual), con
  vista previa en HTML antes de importar y actualización del layout en el mismo formulario. Consulta
  [docs/DESIGN.md](docs/DESIGN.md) (en portugués).
- **Procesos**: etapas con varios botones (avanzar, devolver, cancelar), retornos, decisiones automáticas
  según el valor de los campos, carriles por equipo, ejecutor elegido en el formulario y finales "Finalizado" o
  "Cancelado", dibujados con el patrón de los procesos de SE (carriles verticales, flujos ortogonales, enlaces
  para cancelar y devolver). Reimportar el mismo identificador genera una nueva revisión del mismo proceso.
- **Guía del agente**: el servidor incluye instrucciones, el prompt `planejar_processo` y los recursos
  `sesuite://guia`, `sesuite://regras` y `sesuite://design`, que llevan al agente del pedido al proceso probado.
  En Claude Code la misma guía funciona como skill (ver abajo).
- **Publicación**: importa y libera la revisión del proceso, dejándolo listo para usar.
- **Revisiones**: abre una revisión nueva de un formulario o proceso ya homologado, cambia campos (agrega, quita,
  renombra, sin perder los datos de la tabla), layout y reglas en la revisión y la libera; los procesos pasan a
  usar la nueva revisión del formulario automáticamente.
- **Reglas de formulario**: describe el comportamiento en JSON (mostrar/ocultar secciones, exigir, bloquear,
  completar con el usuario o la etapa, comportamiento por etapa) y el MCP genera la fórmula de SE, validada y
  guardada por el compilador del propio SE. Consulta [docs/REGRAS.md](docs/REGRAS.md) (en portugués).
- **Workflow**: inicia instancias, lista tareas, ejecuta etapas y completa el formulario por las etiquetas de
  los campos.
- **Diseño**: skill propia para formularios de SE (`src/sesuite_mcp/skill_design`), menos genérica: colores de
  la marca, secciones abiertas con línea fina, sin franja lateral de color ni degradado, contraste AA.
- **Documentación**: convierte cualquier proceso o formulario exportado a Markdown.
- **Inicio de sesión real**: entras por el navegador (SSO y MFA funcionan); el MCP nunca ve contraseñas ni
  cookies.

## Cómo funciona

```mermaid
flowchart LR
    A[Agente de IA<br/>Claude, Cursor...] -- MCP --> B[sesuite-mcp]
    B -- abre y controla --> C[Navegador del MCP<br/>perfil propio]
    U([Tú]) -- inicia sesión --> C
    C -- llamadas HTTP<br/>dentro de la sesión --> D[(SE Suite)]
    B -- genera --> E[.seform / .procx]
    E -- import --> D
```

- El MCP abre su propia ventana del navegador y tú inicias sesión en ella una vez. La sesión queda guardada en
  el perfil del MCP y se mantiene activa mientras esté abierto.
- Toda llamada a SE Suite se ejecuta dentro de esa página, con tus permisos de usuario. El MCP trabaja en una
  sola ventana: no se abre ni parpadea ninguna pestaña o ventana extra (solicitudes HTTP; el diseñador y la
  liberación de formularios usan la pantalla de SE en un iframe invisible), y la ventana puede quedar en
  segundo plano.
- Los formularios y procesos se generan en los formatos nativos de exportación de SE Suite (`.seform` y
  `.procx`), a partir de un **modelo exportado de tu propio entorno**, porque este trae configuraciones que
  varían de una empresa a otra (categoría de tabla, tipo de proceso, calendario, situaciones).

## Instalación

Requisitos: Python 3.11+, [uv](https://docs.astral.sh/uv/) y un navegador basado en Chromium
(Chrome, Edge o Brave).

```bash
git clone https://github.com/brayanspagnol/sesuite-mcp.git
cd sesuite-mcp
uv sync
```

<details open>
<summary><b>Claude Code</b></summary>

```bash
claude mcp add sesuite \
  -e SESUITE_URL=https://se.suaempresa.com.br \
  -- uv --directory /caminho/sesuite-mcp run sesuite-mcp
```
</details>

<details>
<summary><b>Claude Desktop / Cursor</b></summary>

```json
{
  "mcpServers": {
    "sesuite": {
      "command": "uv",
      "args": ["--directory", "/caminho/sesuite-mcp", "run", "sesuite-mcp"],
      "env": { "SESUITE_URL": "https://se.suaempresa.com.br" }
    }
  }
}
```
</details>

### Skill para Claude Code (opcional)

La guía del agente y la guía de diseño visual también son skills. Para usarlas en Claude Code:

```bash
ln -s /caminho/sesuite-mcp/src/sesuite_mcp/skill ~/.claude/skills/sesuite-mcp
ln -s /caminho/sesuite-mcp/src/sesuite_mcp/skill_design ~/.claude/skills/sesuite-form-design
```

En otros clientes MCP, usa el prompt `planejar_processo` y los recursos `sesuite://guia` y `sesuite://design-visual`.

### Configuración

| Variable | Obligatoria | Descripción |
|---|:---:|---|
| `SESUITE_URL` | ✅ | Dirección de SE Suite, sin barra al final |
| `SESUITE_BROWSER` | | Ruta del navegador (ej.: `/usr/bin/brave`, `C:\Program Files\...\msedge.exe`) |
| `SESUITE_BROWSER_CHANNEL` | | Canal de Playwright cuando no se usa `SESUITE_BROWSER` (predeterminado `chrome`) |
| `SESUITE_PROFILE_DIR` | | Carpeta del perfil del navegador del MCP (predeterminado `~/.cache/sesuite-mcp/profile`) |
| `SESUITE_DEBUG_PORT` | | Abre la ventana con DevTools remoto en ese puerto, para diagnóstico |

**Usa un usuario propio para el MCP.** SE Suite normalmente acepta una sesión por usuario: si la misma persona
entra a SE en otro navegador y confirma "Usuário conectado. Deseja desconectar?" (usuario conectado, ¿desea
desconectarlo?), la sesión del MCP se cae (y viceversa); con licencia nominativa, SE ni siquiera permite sesiones
simultáneas del mismo usuario. Pide al administrador un usuario técnico (ej.: `mcp-sesuite`) con licencia de
acceso y solo los permisos necesarios: modelado de formularios y procesos, importar/exportar, liberar revisiones,
configurar la seguridad del proceso y, para pruebas, iniciar y ejecutar workflows. Inicia sesión con él en la
ventana del MCP: el perfil del navegador del MCP está separado del tuyo (`SESUITE_PROFILE_DIR`), así que sigues
usando SE con tu usuario en tu navegador de siempre, y todo lo que el MCP cree queda registrado a nombre del
usuario técnico. Alternativa: el administrador puede permitir más de una conexión para el usuario ("Máx. de
conexões" mayor que 1 en los datos del usuario), si la licencia lo permite. Si la sesión se cae de todos modos,
llama a `se_login`: la ventana vuelve a la pantalla de inicio de sesión, sin reiniciar el servidor.

## Herramientas

| Herramienta | Qué hace | Login |
|---|---|:---:|
| `se_login` | Abre el navegador (o devuelve la ventana al login si la sesión se cayó) y espera a que inicies sesión | — |
| `se_build_form` | Genera un formulario con el patrón visual de SE (texto, número, texto largo, fecha, hora, casilla de verificación, opciones, botón, nota, subgrupo) | |
| `se_preview_form` | Dibuja el layout de un `.seform` en HTML, sin acceder a SE | |
| `se_preview_process` | Dibuja un `.procx` (carriles, etapas, decisiones, enlaces, flujos) en HTML, sin acceder a SE | |
| `se_update_form_layout` | Aplica un layout nuevo al mismo formulario, mediante el diseñador de SE | ✅ |
| `se_import_form` | Importa el formulario (nuevo, o en la revisión en edición de uno existente) y guarda la exportación | ✅ |
| `se_export_form` | Exporta un formulario existente por su identificador | ✅ |
| `se_patch_form` | Modifica campos de un formulario existente directamente en la revisión en edición (sin vaciar nada), o de un archivo exportado | |
| `se_open_revision` | Abre una revisión nueva de un formulario o proceso homologado | ✅ |
| `se_release_form` | Libera la revisión del formulario (y lo renombra, si se pide) | ✅ |
| `se_find_instances` | Busca instancias (en curso o cerradas) por proceso, situación, título o fecha | ✅ |
| `se_delete` | Elimina una instancia, proceso, formulario o fuente REST (para limpiar pruebas) | ✅ |
| `se_process_security` | Lee la lista de seguridad del proceso (quién inicia, ve y modifica) | ✅ |
| `se_set_process_security` | Guarda la lista de seguridad del proceso a partir de entradas declarativas | ✅ |
| `se_modeling_access` | Indica si el usuario tiene acceso al modelado de procesos y de formularios | ✅ |
| `se_rest_sources` | Lista las fuentes de datos REST de SE o lee los parámetros de envío y retorno de una | ✅ |
| `se_create_rest_source` | Registra una fuente de datos REST a partir de los ejemplos JSON de envío y retorno | ✅ |
| `se_form_rules` | Crea las reglas del formulario a partir de una descripción declarativa | ✅ |
| `se_form_rule` | Guarda una fórmula escrita a mano (al cargar, guardar, cambiar un campo, clic) | ✅ |
| `se_export_process` | Exporta un proceso por su identificador | ✅ |
| `se_build_process` | Genera un proceso con etapas, botones, retornos, decisiones automáticas, carriles por equipo y finales Finalizado/Cancelado | |
| `se_patch_process` | Modifica un proceso exportado (etapas, botones, ramas, ejecutor, plazo, escalamiento) manteniendo el diagrama | |
| `se_import_process` | Importa un proceso (lo valida antes de enviarlo) | ✅ |
| `se_release_process` | Libera la revisión del proceso | ✅ |
| `se_start_workflow` | Inicia una instancia de workflow | ✅ |
| `se_my_tasks` | Lista las etapas pendientes del usuario conectado | ✅ |
| `se_enabled_steps` | Muestra las etapas habilitadas de una instancia y sus botones | ✅ |
| `se_execute_step` | Ejecuta una etapa mediante la pantalla (se ejecutan las reglas del formulario), completando por las etiquetas | ✅ |
| `se_reassign_step` | Cambia el ejecutor de una etapa habilitada (gestor del workflow), por ejemplo a usted para seguir una prueba | ✅ |
| `se_document_process` | Documenta un proceso en Markdown | |
| `se_document_form` | Documenta un formulario en Markdown | |

## Integración REST (N8N y otros servicios)

SE Suite llama a servicios externos mediante fuentes de datos REST (menú DI001). sesuite-mcp lista esas fuentes
(`se_rest_sources`) y registra nuevas (`se_create_rest_source`) a partir de un ejemplo JSON de lo que se envía y
un ejemplo de la respuesta. Sirve para cualquier servicio REST: una API de la empresa, un ERP, un servicio interno
del propio SE o un workflow de N8N.

El registro depende de lo que tú informes: el agente no inventa direcciones, métodos ni campos. Antes de
registrar, pide:

- la URL del servicio y el método (GET, POST, PUT, DELETE o PATCH);
- un ejemplo del cuerpo enviado y un ejemplo de la respuesta (de ellos salen los campos y los tipos);
- el identificador y el nombre de la fuente en SE y el tiempo de espera;
- la credencial, si el servicio la exige: se registra en SE (menú DI004), nunca en la URL ni en los ejemplos.

### Con N8N

Junto con un servidor MCP de N8N, el mismo agente arma ambos extremos: crea y publica en N8N el workflow con el
webhook y registra en SE Suite la fuente que apunta a él. Dos opciones:

- el [servidor MCP del propio N8N](https://docs.n8n.io/advanced-ai/mcp/accessing-n8n-mcp-server/) (Settings >
  Instance-level MCP), usado en las pruebas de este proyecto;
- [n8n-mcp](https://github.com/czlonkowski/n8n-mcp), servidor de la comunidad.

Probado: un webhook de eco creado en N8N con el MCP de N8N y registrado en SE Suite con `se_create_rest_source`.
La fuente también puede ser una etapa del proceso (actividad de sistema): `se_build_process` arma la etapa que
envía campos del formulario y guarda la respuesta, con un camino de error, y `se_import_process` configura la
integración en SE antes de liberar (la importación de SE descarta esa parte del archivo). Probado con el mismo eco
de N8N: el éxito guarda la respuesta y sigue el flujo; el error (HTTP 500) va a la etapa definida.

## Ejemplo: un ticket completo

```text
Tú: Crea un proceso de tickets de TI. El solicitante lo abre con nombre, área, fecha, prioridad y descripción.
    El triaje puede atender, devolver o cancelar. La atención registra la resolución y el solicitante
    la valida, con la opción de reabrir.
```

El agente usa las herramientas en este orden:

1. `se_build_form` + `se_import_form` → formulario con las secciones "Solicitante" y "Atendimento"
   (texto, fecha, opciones, casilla de verificación "Urgente").
2. `se_form_rules` → la sección Atendimento solo aparece después de la apertura, "Urgente" exige una
   justificación y el solicitante se completa con el usuario conectado.
3. `se_build_process` con las etapas (decisión automática, carriles por equipo y botones que no exigen los
   campos obligatorios):

   ```json
   [
     {"name": "Abertura do chamado", "actions": [{"name": "Enviar", "to": "Urgente?"},
                                                 {"name": "Cancelar", "to": "@cancelado", "skip_required": true}]},
     {"name": "Urgente?", "decision": [{"when": {"field": "urgente", "checked": true}, "to": "Atendimento"},
                                       {"to": "Triagem"}]},
     {"name": "Triagem", "executor": {"team": "TI-TRIAGEM", "name": "Triagem de TI"},
      "actions": [{"name": "Atender", "to": "Atendimento"},
                  {"name": "Devolver ao solicitante", "to": "Abertura do chamado", "skip_required": true},
                  {"name": "Cancelar", "to": "@cancelado", "skip_required": true}]},
     {"name": "Atendimento", "executor": {"team": "TI-SUPORTE", "name": "Suporte de TI"},
      "actions": [{"name": "Resolvido", "to": "Validação do solicitante"}]},
     {"name": "Validação do solicitante", "actions": [{"name": "Aprovar", "to": "@finalizado"},
                                                      {"name": "Reabrir", "to": "Atendimento"}]}
   ]
   ```

4. `se_import_process` + `se_release_process` → proceso publicado.
5. `se_start_workflow` + `se_execute_step` en cada etapa → instancia cerrada como **Finalizado**.
6. `se_document_process` y `se_document_form` → documentación en Markdown, con las reglas legibles.

## Compatibilidad

| Elemento | Estado |
|---|---|
| SE Suite 2.2.4 (versión de exportación 2.02.04) | ✅ validado de punta a punta |
| Otras versiones 2.x | ⚠️ no probado; el MCP falla con el mensaje de SE en lugar de seguir a ciegas |
| Linux | ✅ probado (Brave) |
| Windows / macOS | ⚠️ previsto por Playwright, aún no probado |

Las rutas usadas son las mismas que usa la propia interfaz web de SE Suite, no la API pública documentada. Una
actualización de SE Suite puede cambiar alguna de ellas; por eso cada respuesta inesperada se convierte en un
error explicativo.

## Seguridad

- El MCP actúa con los permisos del usuario que inició sesión: todo lo que crea queda registrado a su nombre.
- Antes de grabar en SE (importar, guardar reglas o diseño, abrir o liberar una revisión, seguridad, iniciar o
  ejecutar una etapa, reasignar, registrar una fuente, eliminar), el MCP le pregunta al usuario. Si el cliente MCP
  admite confirmaciones (elicitation), la pregunta aparece en él; si no, el agente recibe la pregunta y solo sigue
  con el "sí" del usuario. Para automatización, `SESUITE_CONFIRM=0` desactiva las preguntas.
- Las contraseñas y cookies nunca salen del navegador del MCP.
- Prueba primero en un entorno de homologación.
- Las exportaciones reales (`.seform`, `.procx`) pueden contener datos de la empresa y están en el `.gitignore`.

## Hoja de ruta

Hecho:

- [x] Formularios con layout automático, importados sin el asistente de la pantalla
- [x] Diseño con el patrón de los formularios grandes, vista previa en HTML y actualización del layout en el mismo lugar
- [x] Reglas de formulario declarativas: secciones, obligatoriedad, completado, comportamiento por etapa, botones
- [x] Procesos con varios botones, retornos y finales Finalizado/Cancelado
- [x] Decisiones automáticas (gateway con condición en un campo)
- [x] Carriles y ejecutores por equipo; ejecutor definido en el formulario (por la matrícula)
- [x] Diagrama del proceso con el patrón de SE: carriles verticales, flujos ortogonales, enlaces para cancelar y
  devolver, vista previa
- [x] Liberación de revisión, inicio de workflow y ejecución de etapas
- [x] Revisiones: abrir, modificar campos, layout y reglas de un formulario existente, y liberar
- [x] Documentación en Markdown y guía del agente (skill, prompt y recursos MCP)
- [x] Patrón visual único para formularios: encabezado con estado, campos de solo lectura, tema revisado
- [x] Procesos completos: plazo e instrucciones por etapa, etiquetas en los flujos, carril del responsable
- [x] Reglas por etapa en una matriz (qué edita, ve y exige cada etapa), completar una sola vez, historial de
  movimientos y validaciones con alerta
- [x] Una sola ventana: ninguna herramienta abre pestañas ni ventanas extra
- [x] Seguridad del proceso: gestor del workflow, responsable del proceso, quién inicia, quién ve las instancias y
  quién modifica el proceso (lista de seguridad guardada por el MCP después del import)
- [x] Ejemplo completo probado en SE: Kanban de demandas ([examples/kanban](examples/kanban))
- [x] Modificar un formulario existente sin rehacer el layout (agregar, renombrar, quitar campos; reglas conservadas)
- [x] Modificar un proceso existente por partes (etapa, botón, rama, ejecutor, plazo), manteniendo el diagrama
- [x] Seguridad por área, función y área/función; aviso cuando el guardado quita el derecho de exportar
- [x] Búsqueda de instancias y limpieza de pruebas
- [x] Generador de procesos reorganizado y lenguaje de condiciones único para reglas y decisiones
- [x] Escalamiento por plazo (cambio de ejecutor y aviso después de N horas)
- [x] Subproceso (etapa que inicia otro proceso, esperando o no a que termine)
- [x] Actividad de sistema (integración REST, ej.: N8N) y registro de fuentes de datos REST
- [x] Ejecutor "gestor do iniciador" (gestor del iniciador) validado en ejecución
- [x] Listas vinculadas a una tabla que ya existe en SE, en el formulario generado y en el modificado
- [x] Cuadrículas (tabla hija) en formularios generados, con filas llenadas por `se_execute_step`
- [x] Área auxiliar (campos y botones de las reglas) visible solo para un área, como el equipo de TI que mantiene el formulario
- [x] Notificaciones: etapas de mensaje por correo electrónico, aviso al ejecutor, alertas de vencimiento y retraso,
  correos del proceso
- [x] Skill de diseño visual de los formularios, con el tema en los colores de la marca
- [x] Ejecución de etapa mediante la pantalla de la tarea (invisible): las reglas del formulario y los obligatorios
  se ejecutan como para el usuario

Próximos:

- [ ] Formularios responsivos

## Versiones

Los cambios de cada versión están en el [CHANGELOG](CHANGELOG.md) y en las
[releases](https://github.com/brayanspagnol/sesuite-mcp/releases). Para lanzar una versión: actualiza `version` en
el `pyproject.toml` y la sección correspondiente del `CHANGELOG.md`, haz el commit y envía el tag `vX.Y.Z`
(`git tag vX.Y.Z && git push origin vX.Y.Z`); el workflow `release` verifica la versión, genera el paquete y
publica la release con las notas del changelog.

## Contribuir

Los issues y pull requests son bienvenidos. Al reportar un problema, indica la versión de SE Suite (Ajuda →
Sobre, es decir, Ayuda → Acerca de) y el mensaje de error que devolvió la herramienta. Nunca adjuntes
exportaciones reales ni datos de tu empresa.

## Licencia

Distribuido bajo la licencia [MIT](LICENSE).

---

<sub>Proyecto independiente, sin afiliación con SoftExpert. "SoftExpert" y "SE Suite" son marcas de sus
respectivos titulares.</sub>
