# Project Instructions


## Project Overview & Goal

STSkit provides the STSdispo app, an auxiliary front-end (plugin) for the [Stellwerksim](https://www.stellwerksim.de) railroad traffic controller simulation game.
STSdispo produces a number of live visualizations of the simulation state, including
graphical and textual timetables, track allocation, arriving/departing trains, connection matrix, shunting table.
In addition, STSdispo features its own delay prediction algorithm which the user can tweak by setting dependencies between trains.

## Project Setup and Management

- Python version: 3.12.
- GUI Framework: `pyside6`
- Dependency management: `uv` and `pyproject.toml`. 
  Never use `pip` or a `requirements.txt` file.
- Add a dependency with `uv add <package>`. 
  Never use `uv pip` for dependencies.
- Run the app with `uv run stsdispo.py`.
- Branch from `main` as `dev-<name>` and use Conventional Commits.
- Stage changes for review. 
  Don't commit to `master` or push without being asked.
- Testing: nosetests
- Documentation: `zensical` and `zensical.toml`
- Source code documentation: [Google style](https://sphinxcontrib-napoleon.readthedocs.io/en/latest/example_google.html) docstrings parsed by `mkdocstrings`.
  Code format syntax uses single backticks.
  Internal references like [`ZugDetails`][stskit.plugin.stsobj.ZugDetails].
- Linting: Ruff with rules set in pyproject.toml
- Compiling: `uv run python -m nuitka stsdispo.py` builds a standalone executable for distribution.


## Coding Conventions

- Type-hint public functions and methods, including their return types.
- Use `pathlib` for path management. Don't use `os.path`.
- Prefer f-strings over `str.format()` or `%` formatting.
- Follow EAFP: handle exceptions rather than checking conditions up front.
- Write Google-style docstrings for every public function and method.
- Embrace idiomatic Python like comprehensions, generators, and decorators.
- Ask before creating new packages or new files.
- Language: The user interface (and community) is German. 
    German terms are also used in the model and code to keep the concepts consistent.
    General terms can also be in English for conciseness and in accordance with common software engineering practices.
    New docstrings should be written in English.

## Project Structure

- ./stskit - Source code
    - ./stskit/config - example configurations for various signal boxes
    - ./stskit/dispo - central data store, analysis and dispatch
    - ./stskit/model - data model, see [#Architecture]
    - ./stskit/mplsyle - color scheme of matplotlib plots
    - ./stskit/plots - visualization of graph data
    - ./stskit/plugin - client interface to the Stellwerksim API
    - ./stskit/qt - Qt UI files and compiled Python code
    - ./stskit/schema - schema for configuration files
    - ./stskit/utils - generic utilities
    - ./stskit/widgets - Qt application window classes
- ./tests - Test files
- ./docs - Documentation


## Architecture

- Pattern: The project follows loosely a Model-View-Controller architecture.
    - Model: Networkx graph data structures under stskit/model representing the state of the railroad network.
    - View: Qt widgets under stskit/widgets with graphic elements from stskit/plots displaying the model in specific ways.
    - Controller: Changes to the graph data have two sources:
        - Live data from the Stellwerksim interface via XML and modules in stskit/plugin.
        - User input from the views is reported to dispo/betrieb, which in turn notifies the views.
- Key decisions:
    - Networkx graphs are used as the internal database because:
        - The railroad network and schedule data have a graph structure.
        - There are dependencies like connections, couplings, etc. between trains.
        - We want to propagate delays along train journeys using a simple algorithm.
        - The user should be able to add dependencies 'Dispositionsbefehle' and modify graph data.
    - The interface to the Stellwerksim game application uses asynchronous communication using the trio library.
        - This allows us to separate the network interface from the rest of the application.
        - Though, it has some quirks combining it with the Qt application framework.
    - Configuration
        - Most of the configuration data is read from the Stellwerksim API.
        - However, some manual configuration via the `einstellungen.py` module is required and stored in json configuration files.
            The `config` directory contains some example configurations.

## Quality Gates

A task is done only when all of these pass:

- `uv run ruff format` leaves the code unchanged.
- `uv run ruff check` reports no errors.
- `uv run ty` reports no errors.
- `uv run nosetests` reports no errors.


## Constraints

- Ask before adding any external dependency.
- Declare a task done only after the gates pass and docstrings are updated.


## Ignore

Treat everything in `.gitignore` as off-limits to read or edit. On top of that, never open:

- Secrets and `.env` files
- Large data files unrelated to the current task
- Vendored or generated code

## CI/CD

In the `.github` directory, two CI/CD workflows are defined.
Do not trigger these workflows unless asked explicitly!

- `docs.yml` produces documentation on `github.io` upon push to the master branch.
- `release.yml` builds executable files and publishes them to the Releases page when a release tag is pushed.
