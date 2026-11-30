# Science Simulations

Live site: https://ckaspzyk-pixel.github.io/

- `<class>/<sim>/index.html`: the simulations (published unchanged).
- `index.html`, `<class>/index.html`: **generated**. Edit `_catalog.json`, then run `python _tools/build_site.py`.
- `_catalog.json`, `_tools/`: not served on the site (GitHub Pages skips names starting with `_`; `_config.yml` also excludes this README).

Add or update a sim: `python _tools/add_sim.py path/to/sim.html --class grade-11-physics`
(the same file name updates the same sim; use `--update` to replace a sim that came from a different file)
Tests: `python -m unittest discover -s _tools`
