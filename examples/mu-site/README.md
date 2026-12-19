# Hello Mu site

This is a Tend live-image site whose HTML/SVG is rendered by Soil from a typed
`soil.mu.plot.v1` Mu spec. The Mu library is a Tend dependency
(`packages/mu` -> `lib/mu.soil` + `lib/mu_html.soil` + `lib/presentation.soil`
+ `tools/devex`), not a copied library body.

## Run it from a checkout

```sh
cd examples/mu-site
tend lock
tend prepare
tend build
```

The examples repository checkout uses a path dependency (`../../packages/mu`)
so it works when Tend is run with the repository root readable as a dependency
workspace. A standalone project should pin the same package through a git
dependency and its explicit `TEND_CACHE`, for example:

```soil
(dependency "mu@0.3.0"
  (git "https://github.com/ajmwagar/soil.git" "<40-hex-revision>" "packages/mu"))
```

`tend lock` records the resolved package directory, URL, revision and optional
subdir, plus the dependency-first source order. `tend prepare` (the live-preview
image source) and `tend build` use that same locked order. Tend itself never
fetches from the network; populate `$TEND_CACHE/git/<blake3(url)>/<revision>/`
with a checkout/archive from the host or VFS/git owner.

With a Loam live-image kit, start the editable preview:

```sh
tend run --port 8799
# http://127.0.0.1:8799/?image=preview
```

The page renders the Mu SVG server-side, with `+ frequency` / `− frequency`
controls driven by the live image. Edit a definition live through the same
image with:

```sh
printf '%s\n' '(defun tend-app/title () "Mu live edit")' | tend repl
```

The REPL records successful top-level definitions in `src/main.soil` and the
next `tend build` refreshes `build/spore`.

`scripts/test-tend-mu-site.sh` runs the git-subdir dependency, prepare, build
and rendered SVG checks in a disposable workspace.
