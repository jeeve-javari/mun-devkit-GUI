# mun-devkit-GUI

[English](gui.md) · **Español**

Esta es la interfaz de escritorio no oficial para el
[mun-devkit de Play MUN](https://github.com/Play-MUN/mun-devkit). No es un
producto oficial de Play MUN. Los botones ejecutan `mdk` (y, para Play,
`mun`) con los mismos argumentos que escribirías; el panel de registro
muestra esa salida.

```sh
./mdk-gui
# o
./mdk gui
```

Necesita una pantalla (una sesión de escritorio normal, o WSLg en Windows 11).
Python 3.9 o posterior con Tk (`python3-tk` en Debian/Ubuntu).

Las preguntas del SDK siguen en
[Play-MUN/mun-devkit](https://github.com/Play-MUN/mun-devkit). Este fork
sigue la rama `dev` de ese proyecto para la herramienta de anfitrión, las
pistas de Godot y los ejemplos.

## Primera ejecución

En un ordenador que nunca ha compilado un juego de MUN:

1. Obtén este repositorio: clónalo, o descarga
   [v0.3.0](https://github.com/jeeve-javari/mun-devkit-GUI/releases/tag/v0.3.0)
   y descomprime `mun-devkit-gui-v0.3.0.zip`.
2. Abre la ventana (arriba, o el lanzador de Windows más abajo).
3. **Setup**: comprobar, obtener las herramientas de MUN OS, diagnosticar
   Docker, construir el entorno del SDK, luego **Get console image**.
   Instala QEMU 8.2 o posterior si la lista dice que falta QEMU.
4. **Project**: elige un motor, crea el proyecto, Build, Check, Pack.
5. **Simulate**: Play in MUN OS. La consola virtual es una ventana QEMU de
   MUN OS, no el simulador del SDK.

`mdk os fetch` deja el checkout de MUN OS fijado en `.local/mun-os`. Play
usa esa carpeta por defecto. **Get console image** ejecuta `mun get` contra
la vista previa pública:

```text
https://github.com/Play-MUN/mun-os/releases/download/v0.1.0-dev.6/release.json
```

El empaquetado sigue usando la revisión de `mun-os.lock.json`. Un paquete
`.mun` y un `.img` antiguo se copian a ese checkout como
`.local/gamecards/NAME.img` para `mun play --card`.

Si Play falla al momento, la ventana muestra el registro en
`.local/mun/gui-play.log` dentro de la carpeta de mun-os.

## Qué puede hacer

| Pestaña | Acciones | Igual que |
| --- | --- | --- |
| Setup | Comprobar este ordenador, obtener las herramientas de MUN OS, construir el entorno del SDK, obtener la imagen de la consola; **Check for updates** / **Update & restart** | `mdk doctor`, `mdk os fetch`, `mdk env build`, `mun get`; `git fetch` + `git pull --ff-only` |
| Project | Elegir una **pista de motor**, crear un proyecto, construir el motor de Godot una vez, luego compilar / comprobar / empaquetar | `mdk new --engine`; `build.sh` de Godot; `build`, `check`, `pack` |
| Engines | Mapa sincero de cada pista (lista / parcial / planificada) | — |
| Simulate | **Play in MUN OS** (copia el `.mun` / `.img` empaquetado → `mun play --card`); o sesión en contenedor del SDK | `mun play --card …` / `mdk sim --container …` |

**Update & restart** (también el botón **Update…** del encabezado) obtiene el
remoto git de este fork, adelanta tu rama actual y vuelve a abrir la
ventana. Rechaza un árbol sucio o una rama divergente. Necesita un clon git
normal (no un zip sin `.git`).

El script de demostración headless de hello-mun está apagado salvo que el
proyecto abierto sea el ejemplo nativo en C.

### Pistas de motor

Un juego de MUN es siempre un programa **Linux AArch64** en una Game Card.

| Pista | Estado | Crear proyecto |
| --- | --- | --- |
| Nativo (C / SDL2) | Lista | `mdk new` (hello-mun) |
| Godot 3 | Lista | `mdk new --engine godot3`; construye el motor una vez con `engines/godot3/template/build.sh`. Empaqueta `game.pck` más el build MUN de FRT. Aún no probado en una consola |
| Godot 3.6+ | Parcial | solo guía — quédate en el motor Godot 3 fijado |
| Godot 4.7 | Parcial | `mdk new --engine godot4`. Compila y simula; `mdk pack` rechaza el perfil beta con servidor de pantalla (`E-PROFILE-BETA`) |
| Unity | Planificada | guía — hace falta un player arm64 y trabajo de perfil |
| Unreal | Planificada | guía — probablemente un perfil Vulkan más adelante |
| Trae tu propio binario | Lista | andamiaje de la tarjeta nativa; sustituye el ELF de entrada |

Véase [`engines/godot3/README.md`](../engines/godot3/README.md) y
[`engines/godot/README.md`](../engines/godot/README.md). Para un binario
propio: [traer un juego](https://github.com/Play-MUN/mun-os/blob/dev/docs/guides/port-a-game.md).

## Windows (Snapdragon X Elite / ARM, y x86)

Windows nativo no es un anfitrión de compilación de MUN: un juego de
consola es un programa Linux AArch64, y `mdk build` / `mdk sim --container`
necesitan un motor de contenedores que ejecute `linux/arm64`. En Windows ese
camino es **WSL 2 + Docker Desktop**. Jugar en la consola virtual también
necesita **QEMU**. MUN OS oficial indica que una ventana QEMU en Windows
aún no se ha probado.

| Tu PC | Qué ocurre |
| --- | --- |
| Windows en ARM (Snapdragon X Elite y similares) | WSL 2 es ARM64; los contenedores `linux/arm64` corren de forma nativa. QEMU de Windows en ARM usa MSYS2 CLANGARM64 |
| Windows x86-64 | Docker emula `linux/arm64` (más lento). QEMU 8.2+ del instalador de QEMU para Windows |

1. En PowerShell con privilegios, desde la carpeta del repositorio:
   `powershell -ExecutionPolicy Bypass -File .\scripts\windows\Install-MdkGui.ps1`
   Eso instala Tk en WSL cuando puede, pone **mun-devkit-GUI** en el
   Escritorio, e intenta abrir la ventana.
2. O haz doble clic en **`mun-devkit-GUI.bat`** en la raíz del repositorio (`MUN Devkit.bat`
   es el mismo lanzador, conservado para atajos antiguos).
3. Instala [Docker Desktop](https://www.docker.com/products/docker-desktop/) y
   activa la integración con WSL cuando quieras compilar / empaquetar / simular.
4. Instala QEMU y, en la ventana, pulsa **Get console image** antes de Play.

La carpeta del proyecto y las rutas de Play se guardan en
`~/.config/mun-devkit/gui-state.json` al cerrar la ventana.

Si la consola negra parpadea y se cierra: ejecuta el lanzador desde PowerShell
para que el error se quede en pantalla (`.\scripts\windows\Launch-MdkGui.bat`).
También se escribe una copia del registro en `%TEMP%\mun-devkit-launch.log`.
Lo más habitual es que falte Tk (`sudo apt install -y python3-tk` en Ubuntu)
o que WSLg necesite `wsl --update`.

## Descarga

El paquete actual es
[v0.3.0](https://github.com/jeeve-javari/mun-devkit-GUI/releases/tag/v0.3.0):
[`mun-devkit-gui-v0.3.0.zip`](https://github.com/jeeve-javari/mun-devkit-GUI/releases/download/v0.3.0/mun-devkit-gui-v0.3.0.zip).
Descomprime, ejecuta el script de Windows o `./mdk-gui` en macOS / Linux, y
completa Setup una vez. Un zip no tiene `.git`, así que **Update & restart**
necesita un clon. Compilar sigue necesitando Docker (y en Windows, WSL).
Jugar sigue necesitando QEMU y `mun get`. Las etiquetas `v*` posteriores
adjuntan el mismo tipo de zip.

Activa **Issues** en los ajustes de GitHub de este fork si quieres informes
aquí. Los fallos del SDK oficial van a Play-MUN/mun-devkit.

## macOS y Linux

El mismo recorrido que la CLI. En Apple Silicon y Linux ARM64 los
contenedores son nativos. En Linux x86-64, Docker usa emulación para
`linux/arm64`. Play usa `qemu-system-aarch64` en `PATH` (`brew install qemu`
o el paquete de la distribución).
