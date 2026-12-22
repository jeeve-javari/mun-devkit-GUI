# Tu primer juego para MUN

[English](first-game.md) · **Español**

De una carpeta vacía a un juego que arranca, guarda y recupera su partida,
en tu propio ordenador. Una sola página, en orden. Elige cómo quieres hacer
el juego al llegar al paso 3: en C, con Godot 3 o con Godot 4.

Nada de esto necesita una consola. El juego se ejecuta en el **simulador de
sesión** del devkit, que lo arranca como lo hace una consola MUN: los mismos
argumentos, las mismas carpetas, el mismo servicio de guardado, la misma
parada. Lo que el simulador no puede decirte está al final.

## 1. Qué necesitas

- Un ordenador con macOS o Linux, `git` y Python 3.9 o posterior.
- Un entorno de contenedores que ejecute imágenes `linux/arm64`, con la
  orden `docker` (Docker Desktop, OrbStack, Colima o el propio Docker en
  Linux). El juego se compila para la consola dentro de él, y en un
  ordenador que no sea Linux ARM64 también se ejecuta ahí.
- Para empaquetar el juego (paso 6): e2fsprogs 1.47 o posterior (macOS: `brew
  install e2fsprogs`).
- Para un juego con Godot: `curl` (y `unzip` para Godot 4), y el editor de
  Godot de esa versión para trabajar después en tu juego. Estos pasos no
  abren el editor.
- Solo para el `make test` y el `make host` del proyecto en C: un compilador
  de C en tu ordenador, y para `make host` también SDL2 y OpenAL (macOS: `brew
  install sdl2`; OpenAL viene con macOS).

No instalas nada del devkit: `mdk` es un archivo de su carpeta, y cada orden
de abajo dice dónde está.

## 2. Una vez: prepara el devkit

Usa la rama o etiqueta que aparece encima de esta guía en GitHub.
El ejemplo usa `dev`. Para probar una PR de este repositorio, sustituye
`dev` por su rama de origen. Si ya tienes la revisión correcta,
abre su carpeta y empieza en `./mdk new --help`.

```sh
git clone --branch dev https://github.com/Play-MUN/mun-devkit
cd mun-devkit
./mdk new --help
```

Antes de preparar el entorno, comprueba que `./mdk new --help` muestra
`--engine` con `c`, `godot3` y `godot4`. Si falta la opción, revisa qué
rama o etiqueta clonaste.

```sh
./mdk doctor        # lo que este ordenador tiene y lo que le falta
./mdk os fetch      # las herramientas de MUN OS, en la revisión que nombra el devkit
./mdk env build     # el entorno de compilación (necesita red; unos minutos)
```

Ejecuta `./mdk doctor` otra vez: cada línea debe decir `ok`. Una línea que
dice `MISSING` dice también qué hacer.

## 3. Empieza tu juego

Una de estas opciones, desde la carpeta del devkit. `star-well` es el nombre
del proyecto; usa el tuyo (minúsculas, dígitos y `-`).

### En C

```sh
./mdk new star-well --title "Star Well"
```

Un programa pequeño con SDL y OpenGL ES: `src/game.c` es el juego,
`src/main.c` la sesión, el guardado y el bucle.

### Con Godot 3

```sh
engines/godot3/template/build.sh     # una vez: el motor, compilado para MUN
./mdk new star-well --title "Star Well" --engine godot3
```

`game/` es un proyecto de Godot 3 que abres con el editor. La primera orden
compila el motor que ejecuta una consola, de la versión que nombra
`engines/godot3/engine.pin`; es el paso más largo de esta página y se hace
una vez.

### Con Godot 4 (beta)

```sh
engines/godot/template/build.sh      # una vez: el motor, compilado para MUN
./mdk new star-well --title "Star Well" --engine godot4
```

`game/` es un proyecto de Godot 4 que dibuja con Vulkan a través de un
servidor gráfico. **Es una beta**: MUN OS aún no tiene el perfil de
ejecución que necesita; el devkit sigue su propia lectura temprana de él. Hoy puedes compilar,
comprobar y simular el juego; todavía no se puede hacer su imagen, y
`mdk new` lo dice antes que nada.

`mdk new` termina imprimiendo las órdenes del paso siguiente, escritas para
el lugar donde está tu proyecto. El `README.md` del propio proyecto también
las tiene.

## 4. Compílalo y compruébalo

```sh
cd star-well
../mdk build        # para una consola, dentro del entorno de compilación
../mdk check        # lo compilado frente a lo que una consola da a un juego
```

`check` termina con `check: passed`. Un proyecto de Godot 3 recibe además
el aviso `W-HARDEN-BUILD`: el motor se compiló antes, así que no se vieron
las órdenes de compilación de esta vez. El motor de Godot 4 trae las
órdenes con las que se compiló, y `check` juzga esas; un proyecto de
Godot 4 recibe `W-PROFILE-BETA`.

## 5. Juega, guarda y recupera la partida

El ejemplo del que partes se puede dirigir con una lista de pasos, para que
una sesión se juegue sola: `up` suma uno a un contador, `save` pide a la
consola que guarde, `wait` espera la respuesta, `quit` sale.

En C:

```sh
../mdk sim --container --fresh --env MUN_HELLO_HEADLESS=1 --env "MUN_HELLO_SCRIPT=up up save wait quit"
../mdk sim --container --env MUN_HELLO_HEADLESS=1 --env "MUN_HELLO_SCRIPT=up save wait quit"
```

Con Godot 3 o Godot 4:

```sh
../mdk sim --container --fresh --env "MUN_HELLO_SCRIPT=up up save wait quit"
../mdk sim --container --env "MUN_HELLO_SCRIPT=up save wait quit"
```

La primera sesión parte sin partida (`--fresh`). Entre sus
líneas:

```text
restore: no_save (count 0, saves 0)
save confirmed
game exited (0)
saves: 1 written
```

La segunda encuentra lo que dejó la primera:

```text
restore: ok (count 2, saves 1)
```

Ese es todo el contrato de un guardado: el juego pide, la consola escribe y
confirma, y la sesión siguiente lo lee. Las líneas del propio juego empiezan
por el nombre del ejemplo (`hello-mun`); el código ya es tuyo, ese nombre
incluido.

## 6. Empaqueta el juego

Para un juego en C o con Godot 3:

```sh
../mdk pack         # build/star-well.mun (o .img), y un registro de lo que contiene
```

Lo hace y lo vuelve a leer la herramienta de MUN OS, como el archivo que lee
el MUN OS en uso: el paquete del juego `build/star-well.mun` donde los lee,
y la imagen de disco `build/star-well.img` con v0.1.0-dev.5. Para un
proyecto de Godot 4, `mdk pack` responde `E-PROFILE-BETA` y no hace nada: es
el límite de la beta, no un fallo de tu juego.

## Cada día después

La primera sesión de arriba partía de cero a propósito. A partir de ahora:

```sh
../mdk build
../mdk check
../mdk sim --container
```

Sin `--fresh`, el almacenamiento simulado de partidas (`build/sim-card`) conserva tu partida de
una sesión a la siguiente, como el de una consola; `--fresh` lo vacía para
empezar de nuevo. Sin `MUN_HELLO_SCRIPT` nadie juega por ti: el juego sigue
hasta que sale o lo detienes (Ctrl-C). El simulador lo detiene entonces como
una consola, con SIGTERM, y da igualmente el registro de la sesión. En el
entorno de compilación el juego no tiene ventana, así que conserva una lista
de pasos mientras trabajes ahí. En un ordenador sin
tarjeta de sonido, que es el caso dentro del entorno de compilación, la
sesión recibe un dispositivo de sonido silencioso y lo dice en una línea.

Para ver un juego en C en una ventana y oírlo mientras trabajas, compílalo
para tu propio ordenador, desde la carpeta del proyecto:

```sh
make host && MUN_CONTENT_DIR=build-host/content MUN_HELLO_WINDOW=1280x720 build-host/star-well
```

Ese programa se ejecuta fuera de una sesión: se puede jugar, no guardar, y
dice "NOT IN A MUN SESSION". Va a `build-host/`, aparte de `build/`, que
solo contiene lo que recibe la consola: `../mdk build` y `make host` nunca
sustituyen el programa del otro, en ningún orden.

Con Godot 3, cuando tu juego tenga imágenes, sonidos o fuentes, su pack lo
exporta el editor de Godot, no el devkit: expórtalo (Project > Export >
Export PCK/Zip) a un archivo fuera de `build/`, por ejemplo
`export/game.pck`, y nómbralo en `mun-project.toml` con `run = "make
PCK=export/game.pck"`. Cada `../mdk build` copia entonces ese archivo al
contenido del juego, y `check`, `sim` y `pack` lo usan; tu archivo
exportado no se modifica nunca. Vuelve a exportar cuando cambie el juego y
después compila.

## Qué has visto y qué no

| | C | Godot 3 | Godot 4 (beta) |
| --- | --- | --- | --- |
| Compila para una consola y pasa `mdk check` | sí | sí | sí, con el aviso de beta |
| Arranca, guarda y recupera en el simulador | sí | sí | sí |
| Paquete del juego (o imagen de disco) | sí | sí | todavía no |
| En una consola | esta página no lo muestra | esta página no lo muestra | esta página no lo muestra |

El simulador dibuja por software, y en estos pasos el juego en C se ejecuta
sin ventana. Muestra que tu juego arranca como lo arranca una consola,
encuentra su contenido, guarda, recupera y se detiene a tiempo. No muestra
a qué velocidad lo ejecuta una consola, ni lo que hacen su GPU y sus
controladores.

## Siguiente

- `../mdk sim --help` tiene el resto del simulador: un guardado que la
  consola rechaza, uno que nunca responde, una parada cuando el juego dice
  que está listo.
- Guardar desde C: el [README](../README.es.md#guardar-desde-c). Godot:
  [engines/godot3](../engines/godot3/README.md) y
  [engines/godot](../engines/godot/README.md).
- Probar el paquete en la consola virtual de MUN OS, o en una consola con
  la biblioteca activada: el [README](../README.es.md#de-nada-a-una-partida-guardada).
- Todos los códigos con los que `mdk` puede responder: [errors.md](errors.md).
