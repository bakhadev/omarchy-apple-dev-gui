# Omarchy Apple Dev GUI

**Сборка, запуск и публикация iOS-приложений с Windows — без Mac.**
Приложение для Windows поверх [omarchy-apple-dev](https://github.com/joshuaswarren/omarchy-apple-dev) — набора
инструментов, который собирает iOS-приложения на Linux. Omarchy Apple Dev GUI запускает его в WSL и даёт кнопки для
повседневной работы: создать проект, запустить на iPhone, проверить, получить `.ipa` и отправить в TestFlight
и App Store.

[English version](README.md)

![Omarchy Apple Dev GUI: проекты, настройки проекта и действия как в Xcode](docs/screenshot.png)

![Run on Simulator: Flutter-приложение в iOS Simulator, страница x86Sim в браузере](docs/simulator.png)

> **Неофициальный проект.** Не связан с omarchy-apple-dev и с Apple. Программа только запускает скрипты
> omarchy-apple-dev; собирают, подписывают и загружают именно они.
>
> **Run on Simulator** работает благодаря [x86Sim](https://github.com/x86sim/x86sim) — отдельному проекту, который
> запускает iOS Simulator от Apple в Linux. Программа только ставит его по запросу и вызывает.

Интерфейс программы на английском; ниже названия кнопок даны так, как они видны в программе.

## Возможности

- **Проекты**: Swift/SwiftUI (xtool) и Flutter. Создать, клонировать с GitHub или скопировать из папки. Bundle ID,
  версия, название на экране и иконка (PNG 1024×1024, прозрачность убирается сама).
- **Действия как в Xcode**: ▶ Run on iPhone · ✓ Validate (офлайн) · Export .ipa (App Store Connect или
  Development) · ⬆ Distribute: TestFlight · ⬆ Distribute: App Store (загрузка, ожидание обработки Apple, создание
  версии, прикрепление сборки, «What's New»; «Add for Review» на сайте нажимаете вы).
- **App Store Connect**: список сборок со статусом обработки и TestFlight, «Prepare for review» для уже
  загруженной сборки, настройка API-ключа.
- **Run on Simulator** (по желанию, Swift и Flutter): iOS Simulator в WSL на базе
  [x86Sim](https://github.com/x86sim/x86sim), экран — в браузере.
- **Отладка на iPhone**: лог приложения в реальном времени, отчёты о падениях с расшифровкой.
- **Flutter**: flavor и два набора `--dart-define` (для iPhone и для сборок в App Store).
- **Фоновые задачи**: сборки и обновления идут в WSL отдельно от окна — его можно закрыть, задача продолжится, при
  следующем запуске программа покажет ход или результат. Зависшие загрузки перезапускаются сами. По окончании долгой
  задачи — уведомление Windows.
- **Состояние**: WSL, Swift, xtool, iOS SDK, вход Apple, iPhone, Flutter, фоновые задачи.
- **Обслуживание**: обновление omarchy-apple-dev и инструментов, починка, настройка Flutter, история git.

## Что нужно

| Что | Зачем |
|---|---|
| Windows 10/11 с WSL 2 | omarchy-apple-dev работает в Linux |
| WSL-дистрибутив Arch Linux с **установленным omarchy-apple-dev** | сами инструменты (см. ниже) |
| `sudo` без пароля в этом дистрибутиве | программа запускает скрипты без терминала, `sudo` не может спросить пароль |
| [usbipd-win](https://github.com/dorssel/usbipd-win/releases) | передать iPhone из Windows в WSL (Run, логи, отчёты о падениях) |
| Аккаунт Apple Developer | подпись; для TestFlight и App Store — платный |
| API-ключ App Store Connect (`.p8`) | Distribute, Export, список сборок |
| Для Flutter: Flutter в `~/flutter` внутри WSL | Flutter-проекты (Linux-версия Flutter, не Windows) |

### Подготовка WSL (один раз)

1. Поставьте Arch Linux: `wsl --install -d archlinux`, создайте пользователя, включите systemd.
2. Разрешите своему пользователю `sudo` без пароля (например, файл в `/etc/sudoers.d/` со строкой
   `youruser ALL=(ALL) NOPASSWD: ALL`). Сначала разберитесь, что это значит.
3. Склонируйте omarchy-apple-dev в `~/omarchy-apple-dev` и запустите `./install-toolchain.sh` (по его README:
   нужен iOS SDK из загрузки Xcode и вход Apple через `xtool auth`).
4. Для iPhone по USB поставьте usbipd-win в Windows. **Известная проблема:** со стандартным `usbmuxd` 1.1.1 установка
   через USB/IP падает с `muxError` (в логе устройства «message was too large (65536 bytes, max = 65535)»). Помогает
   `usbmuxd`, собранный из upstream git с меньшим `USB_MTU` (например 49151). Какой стоит у вас — видно в панели
   состояния.
5. Для Flutter: склонируйте Linux-Flutter в WSL, например
   `git clone -b stable https://github.com/flutter/flutter.git ~/flutter`, затем в программе
   **Maintenance → Set up Flutter…** (около 7 ГБ загрузки, один раз на версию Flutter).

## Установка

1. Скачайте `OmarchyAppleDevGUI.exe` из [Releases](https://github.com/bakhadev/omarchy-apple-dev-gui/releases)
   (при желании сверьте с файлом `.sha256`).
2. Запустите. Exe не подписан, поэтому Windows SmartScreen может предупредить: **Подробнее → Выполнить в любом случае**.
3. На вкладке **Settings** проверьте дистрибутив WSL, пользователя, папку omarchy-apple-dev и папку проектов.
4. На вкладке **App Store Connect** нажмите **Choose .p8…** (Key ID и Issuer ID подставятся из `xtool auth`).

## Быстрый старт

1. **New project…** → Flutter или Swift → имя и Bundle ID.
2. Версия, название на экране, иконка 1024×1024 → **Save**.
3. Подключите iPhone, разблокируйте, нажмите «Доверять» → **▶ Run on iPhone**.
4. **✓ Validate** — проверить сборку по правилам App Store, ничего не отправляя.
5. Один раз создайте запись приложения на сайте App Store Connect (Apps → + → New App, тот же Bundle ID).
6. **⬆ Distribute: TestFlight** — или **⬆ Distribute: App Store**, чтобы ещё и подготовить версию к ревью.

## Что делает каждая кнопка

Горячие клавиши: **Ctrl+N** — новый проект, **Ctrl+O** — открыть проект, **Ctrl+S** — сохранить настройки проекта, **Ctrl+T** — терминал в папке проекта, **F5** — обновить статус,
**Ctrl+F** — поиск в журнале, **Ctrl+1…4** — вкладки, **F1** — это руководство, **Ctrl+Q** — выход.

### Панель состояния (Status)
Строка «Tools»: ✓ всё в порядке, ⚠ есть проблема (подробности раскрываются сами). **Details ▾** — все проверки:
зелёный — в порядке, жёлтый — замечание, красный — нужно исправить.
- **Refresh** — заново проверить WSL, инструменты и iPhone.
- **Connect iPhone** — передать телефон из Windows в WSL через usbipd (в первый раз попросит права
  администратора). Телефон должен быть разблокирован и «доверять» компьютеру.
- **Maintenance…** — перейти на вкладку обслуживания.
- **WSL background** — обновление или установка, которые идут в WSL сейчас, даже если запущены не из программы.
  Пока они идут, сборки и обслуживание заблокированы.
- **omarchy-apple-dev** (Details) — коммит репозитория, новые коммиты на сервере, новее он или старше коммита,
  с которым проверялась эта версия программы, и число локально изменённых файлов (из-за них `git pull` отказывает).
- **Compatibility** (Details) — на месте ли скрипты omarchy-apple-dev, которые запускает программа, принимаются ли
  флаги, которые она передаёт, и есть ли в `tools/asc.py` функции, которые она импортирует. Красный после
  обновления omarchy-apple-dev означает, что сборка или загрузка скорее всего упадёт: нажмите
  **Roll back omarchy-apple-dev** на вкладке Maintenance.

### Вкладка Projects
В списке все проекты из папки проектов: Swift (`xtool.yml`) и Flutter (`pubspec.yaml` + `ios/`), а также проекты,
добавленные через **Open project…** (синим).
- **New project…** — создать Flutter или нативный Swift, клонировать с GitHub или скопировать папку (с диска
  Windows или из WSL) в папку проектов WSL.
- **Open project…** — добавить существующий проект из любой папки, в WSL (`\\wsl.localhost\…`) или на диске Windows
  (`D:\…`), без копирования. Можно выбрать сам проект или папку над ним. Для диска Windows программа предложит
  скопировать проект в WSL: сборка из `/mnt/…` медленная и может ломаться на правах файлов. Правый щелчок по проекту
  в списке: открыть в Проводнике, VS Code или терминале, или **Remove from list** (файлы остаются). Открытая папка, которой сейчас
  нет (диск не подключён), показана серым, пока не появится снова или не будет убрана из списка.
- **Git history** — коммиты проекта; щелчок по коммиту — его изменения; git pull.
- **VS Code / Project folder / Terminal / Build folder** — открыть проект в VS Code (Remote-WSL), в Проводнике,
  терминал WSL в папке проекта (вкладка Windows Terminal, если он установлен, иначе окно консоли; **Ctrl+T**) или папку
  результатов сборки (Swift `xtool/`, Flutter `build/ios-linux/`).

Настройки проекта (**Save** записывает их в файлы проекта):
- **Bundle ID** — например `com.company.app`; должен совпадать с записью в App Store Connect (`com.example.*` не
  принимается).
- **Version** — видимая версия (1.0, 1.2.3); «last built» — номер последней сборки на диске.
- **Build** — номер сборки (CFBundleVersion) для Validate, Export и Distribute: **pubspec** (`+N` из
  `version: 1.0.0+N`, по умолчанию для Flutter), **manual** (вводится вручную) или **date (auto)** (дата и время UTC,
  не повторяется). **+1** увеличивает номер (в режиме pubspec записывает `pubspec.yaml`). Перед загрузкой номер
  проверяется в App Store Connect: если для этой версии он уже занят, задача сразу останавливается и называет
  свободный; после успешной загрузки номер увеличивается на 1.
- **Display name** — подпись под иконкой.
- **Icon** — PNG 1024×1024; прозрачность убирается.
- **No custom encryption** — записывает `ITSAppUsesNonExemptEncryption = NO`, чтобы сборки в TestFlight не ждали
  вопроса об экспорте шифрования. Не ставьте, если приложение само шифрует нестандартными алгоритмами.
- Блок **Flutter** (для Flutter-проектов): **Flavor**; **dart-define: iPhone** — для Run; **dart-define: App Store** —
  для Validate, Export и Distribute. `KEY=VALUE` через пробел; в Dart: `String.fromEnvironment('KEY')`.

Действия (названия как в Xcode):
- **▶ Run on iPhone** — собрать и поставить на подключённый телефон; галочка «then log» потом открывает лог.
- **▶ Run on Simulator** — собрать проект для симулятора, запустить симулятор iPhone, установить и открыть
  приложение; экран (страница x86Sim) откроется в браузере. Один раз нужно **Maintenance → Set up Simulator…**. Сборка
  лежит в `xtool/simulator/` (Flutter: `build/ios-linux-sim/`, режим debug, с flavor и набором `--dart-define` для
  iPhone). Первая сборка Flutter-приложения со множеством плагинов долгая. Чтобы освободить память, остановите
  устройство на той же странице.
- **✓ Validate (offline)** — как Validate App в Xcode, но без связи с Apple: собрать `.ipa` как для магазина и
  проверить по ~40–50 правилам App Store (Info.plist, иконка, архитектура, подпись…) тестовой подписью. Что офлайн не
  проверить (запись приложения, занятый номер сборки, серверный анализ), Apple проверит при Distribute.
- **Export .ipa…** — подписанный `.ipa` в папку Windows: *App Store Connect* (подпись Apple Distribution, загрузить
  другим способом) или *Development* (ставится на iPhone, зарегистрированные в аккаунте; сертификат и профиль
  создаются сами). Ad Hoc и Enterprise omarchy-apple-dev не умеет.
- **⬆ Distribute: TestFlight** — собрать, подписать вашим сертификатом и загрузить; после обработки Apple
  (5–30 минут) сборка появится в TestFlight.
- **⬆ Distribute: App Store** — то же, затем ждать обработки (до часа; окно можно закрыть), создать версию,
  прикрепить сборку и заполнить «What's New». Отправка на ревью — вручную на сайте.
- **App log** — вывод приложения с iPhone в реальном времени, до **Stop**.
- **Crash reports** — забрать с iPhone отчёты о падениях приложения и расшифровать (сохраняются в `crash-…`).

### Вкладка App Store Connect
Один раз создайте Team API key (App Store Connect → Users and Access → Integrations → Team Keys, роль App Manager),
скачайте `.p8` и нажмите **Choose .p8…** — файл скопируется в `~/.appstoreconnect/private_keys` в WSL (права 600).
**Test key** покажет ваши приложения и проверит запись для выбранного проекта.
- **Builds** — загруженные сборки проекта со статусом обработки Apple и TestFlight.
- **Prepare for review…** — выбрать загруженную и обработанную сборку; создать версию, прикрепить её, заполнить
  «What's New».

### Вкладка Maintenance (каждое действие сначала спрашивает)
- **Update all…** — `git pull` omarchy-apple-dev и повторный `install-toolchain.sh` (новые Swift, xtool, SDK, ipsw).
  Сначала показывает, что произойдёт, в том числе коммит omarchy-apple-dev, с которым проверялась эта версия
  программы; на медленном интернете может идти часами. Исправленный пакет `usbmuxd-wsl` сохраняется. Если в
  репозитории есть локальные правки, `git pull` пропускается (сначала уберите их: `git stash`, обновление,
  `git stash pop`).
- **Roll back omarchy-apple-dev** — вернуть репозиторий к коммиту, с которым проверялась эта версия программы,
  если после обновления сломалась сборка или загрузка. `git reset --hard` на ветке (при локальных правках
  отказывает); Swift, xtool и SDK остаются как есть; **Update all…** потом снова двигает скрипты вперёд.
- **Repair (--repair)** — вернуть регистрацию SDK и патчи Swift (например, после обновления `swift-bin`).
- **Set up Flutter…** — собрать iOS-компилятор Dart для установленного Flutter (`flutter/setup.sh`, ~7 ГБ).
- **Set up Simulator…** — по желанию: поставить [x86Sim](https://github.com/x86sim/x86sim) в WSL, скачать через него
  iOS 27.2 от Apple (~8 ГБ) и создать iPhone. Нужно 45 ГБ свободного места на диске Windows, где лежит WSL. Лицензия
  Apple разрешает её симуляторы только на компьютерах Apple; окно предупредит об этом до загрузки. Заодно собирается
  драйвер Mesa от x86Sim, чтобы рисовала видеокарта, а при карте NVIDIA скачивается FFmpeg, чтобы она кодировала
  картинку для браузера; без них симулятор работает, но менее плавно. Отдельной видеокарте нужен включённый в BIOS
  Resizable BAR. После обновления программы запустите ещё раз: уже установленное сохранится.
- **Task history** — последние 40 задач с результатом и длительностью; клик по задаче показывает конец её лога,
  двойной клик (или **Open log**) — лог целиком. То же — кнопка **History…** над журналом.
- **omarchy-apple-dev history**, **App history**, **Project page**.

### Журнал (Log)
- **Find…** или **Ctrl+F** — поиск по журналу: все совпадения подсвечиваются; Enter / Shift+Enter (или F3) —
  следующее / предыдущее, Esc — закрыть.
- **Errors only** — скрыть всё, кроме строк с ошибками и заголовков задач, к которым они относятся.
- **Save…** сохраняет журнал в файл, **Clear** очищает, **Stop** останавливает текущую задачу.

### Вкладка Settings
Дистрибутив WSL, пользователь, папка omarchy-apple-dev (**Browse…**, если перенесли) и папка проектов.
**Check for new versions of this app once a day** (включено по умолчанию). Запрос анонимный (только название и
версия приложения); **Check now** — проверить сразу.

### Нижняя полоса и обновления
Внизу окна показана версия приложения. Если на GitHub вышел новый релиз, там появляются «Version X is available —
what's new» (страница релиза) и кнопка **⬆ Update to X**. **Update**:
- рядом git-копия этого репозитория: `git pull` и перезапуск;
- просто exe: скачивает новый `OmarchyAppleDevGUI.exe` из релиза, сверяет его SHA-256 с файлом `.sha256` того же
  релиза (при несовпадении ничего не заменяется), подменяет exe (прежний остаётся как `.exe.old` до следующего
  запуска) и перезапускается.

## Где что лежит

| Что | Где |
|---|---|
| Настройки | `%APPDATA%\OmarchyAppleDevGUI\config.json` |
| Журналы задач | `~/.local/share/omarchy-gui/jobs/` в WSL (последние 40) |
| API-ключ | `~/.appstoreconnect/private_keys/` в WSL |
| Результаты сборки | Swift: `<проект>/xtool/`; Flutter: `<проект>/build/ios-linux/` |

## Ограничения

- Чего не умеет omarchy-apple-dev, не умеет и программа: Flutter собирается только в release
  (без hot reload на телефоне), нет подписи Ad Hoc и Enterprise.
- Программа никогда не отправляет приложение на ревью.
- Flutter-проектам без плагинов нужен обход: программа подставляет пустой список плагинов через обёртку
  `~/flutter/bin/omarchy-flutter`, скрытую от git Flutter.

## Сборка из исходников

```powershell
git clone https://github.com/bakhadev/omarchy-apple-dev-gui.git
cd omarchy-apple-dev-gui
powershell -ExecutionPolicy Bypass -File build.ps1   # нужен Python 3.11+ для Windows
```

`build.ps1` сначала запускает тесты и ничего не собирает, если хоть один упал (`-SkipTests` — собрать всё равно).

`OmarchyAppleDevGUI.exe` — небольшой загрузчик со встроенным интерфейсом (`app.py` и пакет `ogui/`). Если рядом с exe
лежит `app.py`, используются он и папка `ogui/` рядом: интерфейс можно править или обновлять через `git pull` и просто
перезапускать, без пересборки.

Иконка — `assets/icon.ico`; её рисует `tools/make_icon.py` (нужен Pillow, только для этого скрипта).

Устройство кода: `app.py` — точка входа (окно, вкладки, общая обвязка); остальное в `ogui/` — `config.py` (константы,
файл настроек), `helpers.py`, `icons.py` (удаление прозрачности PNG), `scripts.py` (bash/Python, выполняемые в WSL) и по
модулю на область: `jobs.py`, `status.py`, `maintenance.py`, `projects.py`, `new_project.py`, `distribute.py`,
`simulator.py`, `appstore.py`, `updates.py`, `history.py`, `logview.py`, `shortcuts.py`. Каждая область — mixin-класс, от которого наследуется `App`.

Тесты: `python -m pip install pytest`, затем `python -m pytest` в корне репозитория (`tests/`), перед сборкой
релиза. Они покрывают логику, которой не нужны окно и WSL; части тестов нужен Linux-bash, на Windows они
пропускаются: чтобы прогнать и их, запустите `python3 -m pytest` в WSL (из `/mnt/c/...`).

## Версии

[Semantic Versioning](https://semver.org): `APP_VERSION` в `ogui/config.py`, раздел в [CHANGELOG.md](CHANGELOG.md) и git-тег
`vX.Y.Z`. В заголовке окна — версия (и `git describe` при запуске из клона репозитория).

## Лицензия

[MIT](LICENSE). omarchy-apple-dev — отдельный проект Joshua Warren, тоже под лицензией MIT.
