"""Go programs Repo2Prod runs inside the sandbox (standard library only)."""

# Lists exported top-level functions of every non-main package with their signatures.
INTROSPECT_GO = r"""package main

import (
	"encoding/json"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

type param struct {
	Name string `json:"name"`
	Type string `json:"type"`
}

type fn struct {
	Dir     string   `json:"dir"`
	Package string   `json:"package"`
	File    string   `json:"file"`
	Name    string   `json:"name"`
	Params  []param  `json:"params"`
	Results []string `json:"results"`
	Doc     string   `json:"doc"`
	Generic bool     `json:"generic"`
}

func typeString(fset *token.FileSet, e ast.Expr) string {
	var b strings.Builder
	switch t := e.(type) {
	case *ast.Ident:
		b.WriteString(t.Name)
	case *ast.ArrayType:
		if t.Len != nil {
			return "[N]" + typeString(fset, t.Elt)
		}
		b.WriteString("[]" + typeString(fset, t.Elt))
	case *ast.StarExpr:
		b.WriteString("*" + typeString(fset, t.X))
	case *ast.SelectorExpr:
		b.WriteString(typeString(fset, t.X) + "." + t.Sel.Name)
	case *ast.MapType:
		b.WriteString("map[" + typeString(fset, t.Key) + "]" + typeString(fset, t.Value))
	case *ast.Ellipsis:
		b.WriteString("..." + typeString(fset, t.Elt))
	case *ast.InterfaceType:
		b.WriteString("interface{}")
	default:
		b.WriteString("?")
	}
	return b.String()
}

func main() {
	root := os.Args[1]
	out := []fn{}
	fset := token.NewFileSet()
	filepath.WalkDir(root, func(path string, d os.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		name := d.Name()
		if d.IsDir() {
			if path != root && (strings.HasPrefix(name, ".") || strings.HasPrefix(name, "_") || name == "vendor" || name == "testdata") {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(name, ".go") || strings.HasSuffix(name, "_test.go") {
			return nil
		}
		file, perr := parser.ParseFile(fset, path, nil, parser.ParseComments)
		if perr != nil || file.Name.Name == "main" {
			return nil
		}
		rel, _ := filepath.Rel(root, path)
		dir := filepath.ToSlash(filepath.Dir(rel))
		for _, decl := range file.Decls {
			f, ok := decl.(*ast.FuncDecl)
			if !ok || f.Recv != nil || !f.Name.IsExported() {
				continue
			}
			item := fn{Dir: dir, Package: file.Name.Name, File: filepath.ToSlash(rel), Name: f.Name.Name,
				Params: []param{}, Results: []string{}, Generic: f.Type.TypeParams != nil}
			if f.Doc != nil {
				item.Doc = strings.TrimSpace(f.Doc.Text())
			}
			for i, field := range f.Type.Params.List {
				t := typeString(fset, field.Type)
				if len(field.Names) == 0 {
					item.Params = append(item.Params, param{Name: "arg" + string(rune('0'+i)), Type: t})
				}
				for _, n := range field.Names {
					item.Params = append(item.Params, param{Name: n.Name, Type: t})
				}
			}
			if f.Type.Results != nil {
				for _, field := range f.Type.Results.List {
					t := typeString(fset, field.Type)
					count := len(field.Names)
					if count == 0 {
						count = 1
					}
					for i := 0; i < count; i++ {
						item.Results = append(item.Results, t)
					}
				}
			}
			out = append(out, item)
		}
		return nil
	})
	sort.SliceStable(out, func(i, j int) bool { return out[i].File < out[j].File })
	json.NewEncoder(os.Stdout).Encode(out)
}
"""

CLOSE_HELPER = """
// repo2prodClose compares got with the recorded JSON, allowing floating-point noise.
func repo2prodClose(t *testing.T, got interface{}, want string) {
	t.Helper()
	raw, err := json.Marshal(got)
	if err != nil {
		t.Fatalf("cannot encode result: %v", err)
	}
	var g, w interface{}
	if err := json.Unmarshal(raw, &g); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal([]byte(want), &w); err != nil {
		t.Fatal(err)
	}
	if !repo2prodEqual(g, w) {
		t.Fatalf("got %s, want %s", raw, want)
	}
}

func repo2prodEqual(a, b interface{}) bool {
	switch bv := b.(type) {
	case float64:
		av, ok := a.(float64)
		return ok && math.Abs(av-bv) <= 1e-9*math.Max(1, math.Abs(bv))
	case []interface{}:
		av, ok := a.([]interface{})
		if !ok || len(av) != len(bv) {
			return false
		}
		for i := range bv {
			if !repo2prodEqual(av[i], bv[i]) {
				return false
			}
		}
		return true
	case map[string]interface{}:
		av, ok := a.(map[string]interface{})
		if !ok || len(av) != len(bv) {
			return false
		}
		for k, v := range bv {
			if !repo2prodEqual(av[k], v) {
				return false
			}
		}
		return true
	default:
		return a == b
	}
}
"""

PORT_HELPER = """
// repo2prodPort returns $PORT, or the port the code used before when it is unset.
func repo2prodPort(fallback string) string {
	if p := os.Getenv("PORT"); p != "" {
		return p
	}
	return fallback
}
"""

HARNESS_GO = """package main

import (
	"encoding/json"
	"fmt"
	"os"

__IMPORTS__
)

type record map[string]interface{}

func run(i int, call func() (interface{}, error)) (rec record) {
	rec = record{"i": i}
	defer func() {
		if r := recover(); r != nil {
			rec["ok"], rec["crashed"], rec["error"], rec["message"] = false, true, "panic", fmt.Sprint(r)
		}
	}()
	first, err := call()
	if err != nil {
		rec["ok"], rec["error"], rec["message"] = false, "error", err.Error()
		return
	}
	second, _ := call()
	a, err := json.Marshal(first)
	if err != nil {
		rec["ok"], rec["crashed"], rec["error"] = false, true, "unrecordable"
		return
	}
	b, _ := json.Marshal(second)
	var value interface{}
	_ = json.Unmarshal(a, &value)
	rec["ok"], rec["result"], rec["deterministic"] = true, value, string(a) == string(b)
	return
}

func main() {
	out := []record{}
__CALLS__
	f, err := os.Create(".r2p/golden.json")
	if err != nil {
		panic(err)
	}
	defer f.Close()
	_ = json.NewEncoder(f).Encode(out)
	fmt.Printf("%d calls recorded\\n", len(out))
}
"""

SERVICE_GO = """// Command service is an HTTP API generated by Repo2Prod. Standard library only.
// Each route calls one function from the original code with the JSON body as arguments.
package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"time"

__IMPORTS__
)

func missing(field string) error { return errors.New("missing field: " + field) }

func writeJSON(w http.ResponseWriter, status int, body interface{}) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(body)
}

// route registers a POST handler that decodes the body and reports errors as 400s.
func route(mux *http.ServeMux, path string, h func(json.RawMessage) (interface{}, error)) {
	mux.HandleFunc(path, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			writeJSON(w, http.StatusMethodNotAllowed, map[string]string{"error": "use POST with a JSON body"})
			return
		}
		raw, err := io.ReadAll(io.LimitReader(r.Body, 1<<20))
		if err != nil || len(raw) == 0 {
			raw = []byte("{}")
		}
		var probe map[string]json.RawMessage
		if json.Unmarshal(raw, &probe) != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "the body must be a JSON object"})
			return
		}
		defer func() {
			if p := recover(); p != nil {
				writeJSON(w, http.StatusInternalServerError, map[string]string{"error": fmt.Sprint(p)})
			}
		}()
		result, err := h(raw)
		if err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
			return
		}
		writeJSON(w, http.StatusOK, map[string]interface{}{"result": result})
	})
}

func newMux() *http.ServeMux {
	mux := http.NewServeMux()
	mux.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
__ROUTES__
	return mux
}

func main() {
	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}
	srv := &http.Server{Addr: ":" + port, Handler: newMux(), ReadHeaderTimeout: 10 * time.Second}
	log.Printf("listening on :%s", port)
	log.Fatal(srv.ListenAndServe())
}
"""
