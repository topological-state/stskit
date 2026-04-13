# Project Instructions


## Project Overview & Goal

Purpose: STSkit provides Python plugins for the Stellwerksim traffic controller simulation game. The primary application is STSdispo.
Core Modules: Focus areas include graph handling, timetable generation, track allocation, and connection matrix visualization.


## Tech Stack
- Language: Python 3.12
- Environment Management: Virtual environment managed by astral/uv
- Installation: no installation needed
- Framework: pyside6
- Testing: Unittest
- Documentation: Zensical
- Source code documentation: mkdocstrings

## Project Structure
- /stskit - Source code
    - /stskit/config - example configurations for various signal boxes
    - /stskit/dispo - central data store, analysis and dispatch
    - /stskit/model - data model, see below
    - /stskit/plots - visualization of graph data
    - /stskit/plugin - xml parsing network interface
    - /stskit/qt - Qt UI files and compiled Python code
    - /stskit/widgets - Qt application window classes
- /tests - Test files
- /docs - Documentation

## Code Style
- Naming: common Python naming, a mix of German and English words
- Linting: Ruff with rules set in pyproject.toml
- Inline documentation: Python docstrings in [Google format](https://sphinxcontrib-napoleon.readthedocs.io/en/latest/example_google.html) for mkdocstrings. 

## Architecture
- Pattern: The project follows loosely a Model-View-Controller architecture.
    - Model: networkx graph data structures under stskit/model
    - View: Qt widgets under stskit/widgets with graphic elements from stskit/plots
    - Controller: changes to the graph data have two sources:
        - Live data from the Stellwerksim interface via XML and modules in stskit/plugin.
        - User input is routed via dispo/betrieb
- Key decisions:
    - networkx graphs have been chosen as internal database because:
       - the railroad network and schedule data has a graph structure,
       - there are dependencies like connections, couplings, etc. between trains,
       - we want to propagate delays along train journeys using a simple algorithm,
       - the user should be able to add dependencies 'Dispositionsbefehle' and modifie graph data.
    - the interface to the Stellwerksim game application uses asynchronous communication using the trio library.
       - this allows us to separate the network interface from the rest of the application.
       - though, it has some quirks combining it with the Qt application framework.

## Testing
- Framework: Unittest
- Coverage requirement: no requirements, test coverage is very low

## Common Commands
- Run: `uv run stsdispo.py`
- Build: `uv sync`
- Test: `uv run nosetests`
- Lint: `uvx ruff check`

## Gotchas
- The nomenclature and documentation is a mix of German and English. The users are German speaking. Moreover, there are railroad terms that I cannot translate to German.

## Workflow Quirks & Conventions

Truth Source: Favor executable code/configuration files over prose documentation; when conflicts exist, trust the executable source.
Command Order: No specific build/test command order was found in the initial read, but the general pattern is lint -> typecheck -> test.
API Interaction: The plugin client interface is exposed via a Python object structure following the Stellwerksim plugin specification (a constant external reference point).

## Areas to Investigate Further (If needed)

To fully populate sections on testing/linting, I recommend:
Reading requirements.txt and requirements-dev.txt to see package dependencies.
Searching the directory structure for setup.py, pyproject.toml, or related build scripts to find the recommended test runner command.
