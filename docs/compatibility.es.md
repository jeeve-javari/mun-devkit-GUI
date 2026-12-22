# Compatibilidad con MUN OS

[English](compatibility.md) · **Español**

Con qué MUN OS funciona el devkit, qué cambia con cada uno, y qué
establece y qué no cada uno de sus pasos. El estado de cada parte del
devkit está en el [estado](../README.es.md#estado) del README.

## El MUN OS en uso

`mdk` toma el formato de la tarjeta, su validador, las reglas de guardado
y la herramienta de tarjetas de un checkout de MUN OS, y no reimplementa
ninguno. Por eso lo que hace una orden sigue al MUN OS que encuentra, y
`mdk` dice cuál es en cada ejecución.

| MUN OS | Cómo lo trata el devkit |
| --- | --- |
| La revisión de `mun-os.lock.json` (una revisión de desarrollo de v0.1.0-dev.6) | La referencia: las comprobaciones de cada pull request se ejecutan contra ella, de forma estricta |
| Una revisión posterior de la rama `dev` de MUN OS | Funciona cuando sus herramientas se leen como el devkit espera; `mdk` dice que difiere de la fijada. Para atar un ordenador a una de esas revisiones con el mismo rigor que a la fijada, ver [otra revisión de MUN OS](../README.es.md#otra-revisión-de-mun-os) |
| v0.1.0-dev.5 (publicada) | Se sigue empaquetando para ella, con lo que tiene esa versión: ver abajo |

Lo que obtiene un juego con cada uno:

| | v0.1.0-dev.5 | la revisión fijada |
| --- | --- | --- |
| Lo que escribe `mdk pack` | la imagen de disco `NAME.img` | el paquete del juego `NAME.mun` |
| La edición del juego en el registro | ninguna: esa versión no da ninguna | sí |
| Un tamaño no indicado en el proyecto | el de MUN OS por defecto, 64 MiB | ajustado al contenido, con sitio para las partidas |
| El menú propio de un juego (`[menu.ID]`) | rechazado (`E-MENU`): esa versión no tiene | sí |
| Guardados por carpeta (`[saves]`) | sí | sí |
| Profundidad, entradas y rutas del contenido comprobadas por `mdk check` | ese MUN OS no las declara, así que no se comprueban | comprobadas (`E-CONTENT-BOUNDS`) |
| Comillas en el nombre de un archivo | se empaqueta | se empaqueta, y se relee nombre a nombre |
| La pantalla frontal (`[front_display]`, experimental) | rechazada (`E-FRONT-DISPLAY`): esa versión no la tiene | se declara, se comprueba, se empaqueta y se simula ([más](front-display.es.md)); el panel simulado necesita Linux (`--container`) |

Un paquete hecho con un MUN OS es para consolas que ejecutan ese o uno
posterior. Un proyecto no está atado a uno: el mismo `mun-project.toml` se
empaqueta con cada uno, y el registro junto al paquete dice cuál lo hizo.

## Qué establece cada paso

| Paso | Establece | No establece |
| --- | --- | --- |
| `mdk check` | El ejecutable de entrada es un programa que una consola puede arrancar, enlaza solo lo que promete su perfil, y la descripción del proyecto pasa las reglas del propio MUN OS | Nada sobre cómo se ejecuta el juego |
| `mdk pack` | La herramienta de MUN OS hizo el paquete, lo releyó entero, y una consola lo aceptaría; el registro describe esos mismos bytes | Que el paquete se haya arrancado en una consola |
| `mdk sim` | El juego sigue los contratos de la sesión: sus argumentos y carpetas, guardar y recuperar, la opción de menú con la que arrancó, cómo termina | El aislamiento de la consola, sus límites de memoria y tareas, sus dispositivos, su almacenamiento, la primera imagen en una pantalla ([los límites](limits.es.md)) |
| `mdk sim --container` | Lo mismo, con las bibliotecas del entorno del SDK y, para un perfil beta, un servidor gráfico y un renderizador por software | La GPU de la consola, su controlador ni su velocidad |
| Una consola | Todo lo demás | |

Nada de lo que hace el devkit se ha arrancado todavía en el hardware de
una consola. Lo que solo se ha visto en ordenadores está marcado así en el
README.

## La pantalla frontal: qué se ha probado, y dónde

La pantalla frontal es experimental en MUN OS y aquí. Lo que establecen
sobre ella las comprobaciones del propio devkit, y lo que solo puede
establecer una consola:

| | Probado | Dónde |
| --- | --- | --- |
| La declaración (`[front_display]`) se juzga con la regla de MUN OS, se empaqueta y se lee de vuelta del paquete | sí | cualquier ordenador, con las herramientas de MUN OS |
| El panel simulado acepta y descarta cada mensaje como el servicio de pantalla de MUN OS, y responde igual | sí | el entorno SDK (Linux), contra el código del propio servicio |
| El cliente en C entrega al servicio y al panel simulado las imágenes que recibió, sin panel, con uno ocupado, uno que desaparece, uno en reposo, y con una respuesta errónea o tardía | sí | el entorno SDK, compilado con los sanitizadores de direcciones y de comportamiento indefinido |
| `samples/panel-ramp`, `samples/panel-sonar`, `samples/panel-lock` y `samples/panel-terminal` en sesiones con el panel presente, ausente, ocupado y en reposo; la rampa con el panel perdido, y la cerradura y la terminal con el panel perdido a mitad de partida | sí | `mdk sim --container` |
| El adaptador de Godot 4: el cliente dentro de la compilación del motor para MUN, sus imágenes tal como las recibe el panel, sus rechazos, un panel borrado y uno cerrado, uno ocupado, y un juego sin panel | sí | `mdk sim --container`, la compilación de Godot 4 para MUN con su pantalla sin cabeza |
| Las reglas del sonar, la cerradura y la terminal (`make test`) | sí | cualquier ordenador |
| El dibujo del sonar, la cerradura y la terminal en la pantalla principal | solo a mano, con un renderizador por software y una pantalla virtual | fuera de las comprobaciones |
| Una imagen en el panel de una consola; su brillo, atenuación, desplazamiento de píxeles y reposo; el ritmo que muestra de verdad | no | hace falta una consola |
| El servicio de pantalla tal como lo ejecuta la consola: su propio usuario, su comprobación de quién se conecta, su reinicio en mitad de una sesión | no | hace falta una consola |
| Los botones y la palanca de un mando, y una pérdida de foco, llegando a las escenas; su pantalla principal en un televisor | no | hace falta una consola |

Así, un juego que supera todo lo anterior habla el protocolo del panel
tal como lo lee el código de MUN OS y se juega igual sin el panel. Si sus
imágenes se ven bien en el propio panel lo tiene que mostrar una consola.

## Motores

| Motor | Estado | Paquete |
| --- | --- | --- |
| C con SDL2, OpenGL y OpenAL | disponible | sí |
| Godot 3, la compilación que nombra `engines/godot3/engine.pin` | disponible en el simulador; sin validar todavía en una consola (abajo) | sí |
| Godot 4.7.2 | beta | no |
| Un servidor gráfico y Vulkan 1.3 (`linux-arm64-wayland-v0`) | beta | no |

Godot 4 y Vulkan siguen en beta, y no se hace paquete para ellos, hasta
que MUN OS tenga un perfil de ejecución aceptado que dé a un juego un
servidor gráfico: el perfil beta es una lectura temprana del propio
devkit. Una imagen dibujada por un dispositivo Vulkan por software en el
simulador no dice nada sobre una consola.

Godot 3 está todavía sin validar en una consola. El motor abre
`libGLESv2.so.2` cuando empieza a dibujar, y SDL abre `libudev.so.1` para
encontrar los dispositivos de entrada; ninguna está en la lista de
bibliotecas del propio programa. La revisión de MUN OS a la que está
fijado el devkit promete las dos a un juego del perfil GL (`libgles2` y
`libudev1`), y el devkit toma los paquetes de un perfil de la lista del
MUN OS con el que comprueba. Frente a una revisión anterior, como el `dev`
de MUN OS en `9666e3292f91`, cuya lista e imagen del sistema no tienen
ninguna, `mdk sim --libraries` las nombra como no prometidas, y no se
espera que un paquete de Godot 3 dibuje allí. De un paquete de Godot 3
que pasa `mdk check`, se empaqueta y funciona en el simulador todavía no
se sabe que dibuje en una consola: eso lo ha de mostrar una consola con
la revisión fijada.
