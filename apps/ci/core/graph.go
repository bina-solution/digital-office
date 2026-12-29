package ci

import (
	"fmt"
	"path"
	"regexp"
	"sort"
	"strings"
	"unicode/utf8"
)

// Graph is who reads whom among the apps at a commit, as their own files show it. It is INFERRED from the text of
// the files, not declared and not traced — the fallback until each suite's inputs are recorded from what it really
// reads (plans/ci-wheel.yaml) — so it reads on the safe side where it cannot tell, and narrow where a reference
// plainly cannot run: a dependent too many runs a suite too many; a dependent too few is a red the line's full
// proof finds.
//
//   - Reads[app][id]: the first file of app's that reaches into apps/<id>/.
//   - Imports[app][id]: the same, through a file that other code can import — an app's own module, not a test and
//     not configuration. Only these carry a change on: if app B's module reaches into app C, then C's change is a
//     change of B's for every app that reads B. A test is read by nobody, and a compose file or a manifest is data.
//   - Everyone: the apps with a TEST that walks the office's apps as a whole (a scan of every manifest, a test of
//     every file) — it runs whenever any app changed. A module that walks the apps does so on the office it runs in;
//     its tests give it a tree of their own.
type Graph struct {
	Reads    map[string]map[string]string `json:"reads"`
	Imports  map[string]map[string]string `json:"imports"`
	Everyone map[string]string            `json:"everyone"`
}

// The files that can carry a dependency, by extension. Prose and markup never run, and no other app's suite reads
// through them — a README that names apps/n8n/, a page's comment that names apps/dgo-extend/identity.py: if a test of
// app X reads app Y's files, the reference is in X's TEST, which is code. Code carries both forms (the path written
// whole, or built in pieces); configuration (JSON, YAML, a compose file, a template) the whole path only — "apps"
// as a quoted word there is a key, not a path.
var (
	proseExt = map[string]bool{".md": true, ".markdown": true, ".txt": true, ".rst": true, ".adoc": true,
		".html": true, ".htm": true, ".css": true, ".scss": true, ".ejs": true, ".svg": true, ".csv": true, ".log": true}
	codeExt = map[string]bool{"": true, ".py": true, ".pyw": true, ".js": true, ".mjs": true, ".cjs": true, ".ts": true,
		".mts": true, ".tsx": true, ".jsx": true, ".sh": true, ".bash": true, ".go": true, ".lua": true, ".rb": true,
		".pl": true, ".php": true, ".ps1": true, ".cmd": true, ".bat": true}
)

// isTest is a file no other code imports: a test as G72 finds them (test_*, *selftest*, *selfcheck*), a *.test.*
// or *_test.* file, or anything under a test/ or tests/ folder.
func isTest(file string) bool {
	base := path.Base(file)
	if strings.HasPrefix(base, "test_") || strings.Contains(base, "selftest") || strings.Contains(base, "selfcheck") ||
		strings.Contains(base, ".test.") || strings.Contains(base, "_test.") {
		return true
	}
	return strings.Contains("/"+file, "/test/") || strings.Contains("/"+file, "/tests/")
}

// isComment is a line that is all comment: what it names never runs. (Not a bare "*" or "--": a shell `case`'s
// `*)` and a command continued on a `--volume ../x:/y \` line run.)
func isComment(line string) bool {
	t := strings.TrimSpace(line)
	for _, p := range []string{"#", "//", "/*", "* ", "*/", "<!--", "-- "} {
		if strings.HasPrefix(t, p) {
			return true
		}
	}
	return t == "*"
}

// codePart is a line without its trailing comment (` # …` in Python and shell, ` // …` in JS) — what runs of it.
func codePart(line, ext string) string {
	cut := " #"
	if ext != ".py" && ext != ".pyw" && ext != ".sh" && ext != ".bash" && ext != "" && ext != ".rb" && ext != ".pl" {
		cut = " //"
	}
	if i := strings.Index(line, cut); i >= 0 {
		return line[:i]
	}
	return line
}

// executesRE is a line that brings another file's code into this one, or runs it: an import, a require, a path put on
// sys.path, a module loaded from a file, a script sourced or started. Only such a line carries a change on (Imports):
// this codebase's modules name other apps' files all the time in docstrings and messages, and those never run.
var executesRE = regexp.MustCompile(`^\s*(from\s+\S+\s+)?import\s|\bimport\(|\brequire\(|\bfrom\s+['"]|sys\.path\.|` +
	`importlib|spec_from_file_location|run_path\(|\bexec\(|subprocess\.|\bPopen\(|os\.system\(|os\.exec|` +
	`\bspawn(Sync)?\(|\bexecFile(Sync)?\(|\bfork\(|^\s*(source|\.)\s|^\s*(exec\s+)?(bash|sh|python3?|node)\s|` +
	`^\s*"?\$\{?[A-Za-z_]+\}?/`)

var (
	// "apps" quoted, and what follows it on its line: a joiner and a quoted name (REPO / "apps" / "n8n", "apps", "x")
	appsWordRE = regexp.MustCompile(`["']apps["']`)
	nextIDRE   = regexp.MustCompile(`^\s*\)?\s*[,/+]\s*(?:str\()?\s*["']([a-z0-9][a-z0-9._-]*)["']`)
	// the path written whole: apps/<id>, or a relative ../…/<name>[/<name>] that may land in apps/
	wholeRE = regexp.MustCompilePOSIX(`apps/[a-z0-9][a-z0-9._-]*|(\.\./)+[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)?`)
	// a quoted path part: «"apps"», «'n8n'» — with up to 12 characters before it that hold no quote (so one match never
	// swallows the quoted word before it: POSIX matching is leftmost-LONGEST) and the one after it; and the two roots
	// side by side — ("apps", "platform-base"), root / "apps", root / "platform-base" — as one longer match: a walk
	partRE = regexp.MustCompilePOSIX(`[^"']{0,12}["']apps["'][^"']{0,16}["']platform-base["']|` +
		`[^"']{0,12}["']platform-base["'][^"']{0,16}["']apps["']|[^"']{0,12}["'][a-z0-9][a-z0-9._-]*["'].?`)
)

// ReadGraph reads the graph at rev with ONE `git grep` over the apps' tracked text files (binary files left out),
// whose lines are then read here. owners are the apps whose files are read; targets the ids a file may reach (an app
// the change removed is among them, so its readers still run).
//
// A line reaches into an app when it names its folder whole — apps/<id>, or a relative ../<id> that lands in apps/
// from the file's own folder — or, in code, builds that path in pieces: it quotes "apps" as a path part and the file
// quotes the id ("drive", 'n8n'): a test's `parents[4] / "apps" / "n8n"`, a tool's path.join(OFFICE, "apps",
// "operatives"). A quoted word that is a key — d.get("apps"), o["apps"], {"apps": …} — is no path part, and a line that
// is all comment names nothing. A test that quotes "apps" beside "platform-base", or "apps" and no app's id, walks
// every app. An error when git cannot answer (git grep's exit 1 with nothing printed is "no match", an empty answer).
func ReadGraph(git Git, rev string, owners []string, targets map[string]bool) (*Graph, error) {
	isOwner := map[string]bool{}
	for _, id := range owners {
		isOwner[id] = true
	}
	// the lines worth reading: a path written whole, or a quoted "apps", "platform-base" or app id (the pieces of a
	// path may sit on different lines: APPS = ROOT / "apps" here, APPS / "n8n" further down)
	ids := make([]string, 0, len(targets))
	for id := range targets {
		ids = append(ids, strings.ReplaceAll(id, ".", `\.`))
	}
	sort.Strings(ids)
	words := strings.Join(append([]string{"apps", "platform-base"}, ids...), "|")
	// the flags say what a user's config could otherwise change (color.grep, grep.lineNumber, grep.column: a colour code
	// or a number before each line, and no edge would be read — the second reader, 2026-11-25)
	out, err := git("grep", "--no-color", "--no-line-number", "--no-column", "-z", "-I", "-E",
		`apps/[a-z0-9]|\.\./[a-z0-9]|["'](`+words+`)["']`, rev, "--", AppsRoot)
	if err != nil && !(exitCode(err) == 1 && len(out) == 0) {
		return nil, err
	}
	g := &Graph{Reads: map[string]map[string]string{}, Imports: map[string]map[string]string{}, Everyone: map[string]string{}}
	add := func(m map[string]map[string]string, owner, id, file string) {
		if id == owner || !targets[id] {
			return
		}
		if m[owner] == nil {
			m[owner] = map[string]string{}
		}
		if _, seen := m[owner][id]; !seen {
			m[owner][id] = file
		}
	}
	// edge is one reference: always a read; an import too when it is on a line of a module that runs it
	edge := func(owner, id, file string, runs bool) {
		add(g.Reads, owner, id, file)
		if runs && codeExt[path.Ext(file)] && !isTest(file) {
			add(g.Imports, owner, id, file)
		}
	}
	// whole is every app a text names whole (apps/<id>, or ../… resolved from the file's folder)
	whole := func(file, text string) []string {
		var ids []string
		for _, m := range wholeRE.FindAllString(text, -1) {
			if i := strings.Index(m, AppsRoot); i >= 0 { // apps/<id> as written (also inside ../../apps/<id>)
				id, _, _ := strings.Cut(m[i+len(AppsRoot):], "/")
				ids = append(ids, id)
			}
			if strings.HasPrefix(m, "../") { // and as the file's own folder resolves it
				if rest, ok := strings.CutPrefix(path.Join(path.Dir(file), m), AppsRoot); ok {
					id, _, _ := strings.Cut(rest, "/")
					ids = append(ids, id)
				}
			}
		}
		return ids
	}
	type quoted struct {
		apps, roots, own bool
		open             bool // an "apps" that no app's id follows: the root itself, walked or globbed
		ids              []string
	}
	files := map[string]*quoted{}
	var order []string
	for _, line := range strings.Split(string(out), "\n") {
		if line == "" {
			continue
		}
		// every line is "<rev>:<path>\0<text>"; one that is not says git answered in another shape than the one asked
		// for, and an edge read from it would be a guess: everything runs instead
		where, text, ok := strings.Cut(line, "\x00")
		file, prefixed := strings.CutPrefix(where, rev+":")
		if !ok || !prefixed {
			return nil, fmt.Errorf("git grep answered a line not shaped <rev>:<path>\\0<text> (%.80q)", line)
		}
		owner, _, inside := strings.Cut(strings.TrimPrefix(file, AppsRoot), "/")
		ext := path.Ext(file)
		if !inside || !isOwner[owner] || proseExt[ext] || isComment(text) {
			continue
		}
		code := codePart(text, ext)
		runs := executesRE.MatchString(code)
		for _, id := range whole(file, text) {
			edge(owner, id, file, false)
		}
		if runs {
			for _, id := range whole(file, code) {
				edge(owner, id, file, true)
			}
		}
		// pieces: code only, and never what a browser runs (a page's script builds addresses, not paths into the
		// checkout)
		if !codeExt[ext] || strings.Contains("/"+file, "/static/") {
			continue
		}
		var lineApps bool
		var lineIDs []string
		for _, m := range partRE.FindAllString(text, -1) {
			q := files[file]
			if q == nil {
				q = &quoted{}
				files[file] = q
				order = append(order, file)
			}
			if strings.Contains(m, "platform-base") && strings.Count(m, `"`)+strings.Count(m, "'") >= 4 {
				q.apps, q.roots = true, true
				continue
			}
			pre, word, post, ok := quotedWord(m)
			isPart := ok && !isKey(pre, post)
			switch {
			case !isPart || word == "platform-base":
			case word == "apps":
				q.apps, lineApps = true, true
			case word == owner:
				q.own = true
			case targets[word]:
				q.ids = append(q.ids, word)
				lineIDs = append(lineIDs, word)
				// a path built on to the id with no "apps" in the file at all — os.path.join(HERE, "..", "..",
				// "computers", "herd.yaml"), os.path.join(APPS, "drive-local", …) — still reaches into the app
				if joined(pre) {
					edge(owner, word, file, false)
				}
			}
		}
		// each "apps" part either goes on to an app — REPO / "apps" / "n8n", join(ROOT, "apps", "indox") — or is the
		// root itself: ("apps", "platform", …), (REPO / "apps").glob(…), join(OFFICE, "apps", app_id)
		if lineApps {
			for _, at := range appsWordRE.FindAllStringIndex(text, -1) {
				if post := text[at[1]:min(at[1]+1, len(text))]; isKey(text[:at[0]], post) {
					continue
				}
				next := nextIDRE.FindStringSubmatch(text[at[1]:])
				if next == nil || !(targets[next[1]] || next[1] == owner) {
					files[file].open = true
				}
			}
		}
		if runs && lineApps { // sys.path.insert(0, str(REPO / "apps" / "drive")) — built and run on one line
			for _, id := range lineIDs {
				if strings.Contains(code, `"`+id+`"`) || strings.Contains(code, `'`+id+`'`) {
					edge(owner, id, file, true)
				}
			}
		}
	}
	sort.Strings(order)
	for _, file := range order {
		q := files[file]
		if !q.apps {
			continue
		}
		owner, _, _ := strings.Cut(strings.TrimPrefix(file, AppsRoot), "/")
		// both roots walked, or an "apps" that goes on to no app's name (a variable, a loop's item, a glob): every app
		// — when a test does it. "apps" followed by an app's id, the file's own or another's, is a path into that app.
		if q.roots || q.open {
			if isTest(file) {
				if _, seen := g.Everyone[owner]; !seen {
					g.Everyone[owner] = file
				}
			}
			continue
		}
		for _, id := range q.ids {
			edge(owner, id, file, false)
		}
	}
	// a symbolic link is a blob git grep never reads: a link of app A into app B makes B's change A's, as code
	if err := linkEdges(git, rev, isOwner, func(owner, id, file string) { edge(owner, id, file, true) }); err != nil {
		return nil, err
	}
	return g, nil
}

// linkEdges reads every symbolic link under apps/ at rev and calls edge for each that lands in another app, resolved
// from the link's own folder. An error when git cannot answer.
func linkEdges(git Git, rev string, isOwner map[string]bool, edge func(owner, id, file string)) error {
	out, err := git("ls-tree", "-r", "-z", rev, "--", AppsRoot)
	if err != nil {
		return err
	}
	for _, entry := range nulList(out) {
		meta, file, ok := strings.Cut(entry, "\t")
		fields := strings.Fields(meta)
		if !ok || len(fields) != 3 || fields[0] != "120000" {
			continue
		}
		owner, _, inside := strings.Cut(strings.TrimPrefix(file, AppsRoot), "/")
		if !inside || !isOwner[owner] {
			continue
		}
		target, err := git("cat-file", "blob", fields[2])
		if err != nil {
			return err
		}
		if rest, ok := strings.CutPrefix(path.Join(path.Dir(file), string(target)), AppsRoot); ok {
			id, _, _ := strings.Cut(rest, "/")
			edge(owner, id, file)
		}
	}
	return nil
}

// pathPart reads one quoted-word match: the word, and whether it is a path part rather than a key — a key is
// followed by ':' ({"apps": …}), sits in [ ] alone (o["apps"]), or is what a lookup asks for (d.get("apps"),
// d.pop(…), d.setdefault(…), m.has(…), getattr(…)).
func pathPart(match string) (word string, isPart bool) {
	pre, word, post, ok := quotedWord(match)
	return word, ok && !isKey(pre, post)
}

// quotedWord splits one match of partRE: what stands before the quoted word, the word, and the one character after
// it (a whole character: `"apps"→` ends in three bytes, not one).
func quotedWord(match string) (pre, word, post string, ok bool) {
	if last, size := utf8.DecodeLastRuneInString(match); size > 0 && last != '"' && last != '\'' {
		post, match = match[len(match)-size:], match[:len(match)-size]
	}
	if len(match) < 2 {
		return "", "", "", false
	}
	open := strings.LastIndexAny(match[:len(match)-1], `"'`)
	if open < 0 {
		return "", "", "", false
	}
	return match[:open], match[open+1 : len(match)-1], post, true
}

// joined is a quoted word that a path is built on to: what stands before it ends in a joiner — `, ` in
// os.path.join(HERE, "..", "computers"), `/ ` in Path(HERE) / "drive-local", `+ ` in a string built by hand.
func joined(pre string) bool {
	t := strings.TrimRight(pre, " \t")
	return strings.HasSuffix(t, ",") || strings.HasSuffix(t, "/") || strings.HasSuffix(t, "+")
}

// isKey is a quoted word, between the text before it and the character after it, used as a key.
func isKey(pre, post string) bool {
	if post == ":" || (post == "]" && strings.HasSuffix(pre, "[")) {
		return true
	}
	for _, lookup := range []string{"get(", "pop(", "setdefault(", "has(", "getattr("} {
		if strings.HasSuffix(pre, lookup) {
			return true
		}
	}
	return false
}

// Closure is what runs when the apps in direct changed, each with why:
//   - each of them (an app the change removed has no suites left, but its readers still run);
//   - every app whose MODULE reaches into one of them, to the end — its code changed with theirs;
//   - every app with any file that reaches into one of those (a test, a compose file, a module);
//   - every app with a test that walks every app.
func (g *Graph) Closure(direct []string, known map[string]bool) map[string]string {
	because := map[string]string{}
	if len(direct) == 0 {
		return because
	}
	changed := map[string]string{} // id → why its code counts as changed
	for _, id := range direct {
		changed[id] = "changed"
	}
	importers := map[string][]string{} // id → the apps whose modules reach into it, sorted
	readers := map[string][]string{}   // id → every app that reaches into it, sorted
	for owner, reads := range g.Reads {
		for id := range reads {
			readers[id] = append(readers[id], owner)
		}
	}
	for owner, imports := range g.Imports {
		for id := range imports {
			importers[id] = append(importers[id], owner)
		}
	}
	for _, m := range []map[string][]string{readers, importers} {
		for id := range m {
			sort.Strings(m[id])
		}
	}
	frontier := append([]string{}, direct...)
	sort.Strings(frontier)
	for len(frontier) > 0 {
		var next []string
		for _, id := range frontier {
			for _, owner := range importers[id] {
				if _, in := changed[owner]; in {
					continue
				}
				changed[owner] = "its module " + g.Imports[owner][id] + " reaches into " + AppsRoot + id + "/, which changed"
				next = append(next, owner)
			}
		}
		sort.Strings(next)
		frontier = next
	}
	for id, why := range changed {
		if known[id] {
			because[id] = why
		}
	}
	for _, id := range sortedKeys(changed) {
		for _, owner := range readers[id] {
			if _, in := because[owner]; !in && known[owner] {
				because[owner] = "its " + g.Reads[owner][id] + " reaches into " + AppsRoot + id + "/"
			}
		}
	}
	for owner, file := range g.Everyone {
		if _, in := because[owner]; !in && known[owner] {
			because[owner] = "its test " + file + " walks every app"
		}
	}
	return because
}
