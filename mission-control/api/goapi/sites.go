package main

import (
	"go/ast"
	"go/parser"
	"go/token"
	"path"
	"sort"
	"strconv"
)

// A sitesRequest asks where the declarations of packages are used: the
// packages, and the text of every file that may use one.
type sitesRequest struct {
	Modules []sitesModule     `json:"modules"`
	Files   map[string]string `json:"files"`
}

type sitesModule struct {
	ID string `json:"id"`
	// Files are the files of the package.
	Files []string `json:"files"`
	// ImportPath is what other packages import it by, or "" when unknown.
	ImportPath string `json:"importPath"`
}

type site struct {
	File string `json:"file"`
	Line int    `json:"line"`
	// Possible marks a match by name alone: a method called on a value whose
	// type the parser does not know.
	Possible bool `json:"possible,omitempty"`
	// Within is the function around the site, and Start the line it starts on.
	Within string `json:"within,omitempty"`
	Start  int    `json:"start,omitempty"`
}

type symbol struct {
	Module string `json:"module"`
	// Name is "Open", or "Store.Get" for a method.
	Name  string `json:"name"`
	File  string `json:"file"`
	Line  int    `json:"line"`
	Sites []site `json:"sites"`

	seen map[string]int
}

type sitesResponse struct {
	Symbols []*symbol `json:"symbols"`
}

// A target is one package whose uses are looked for.
type target struct {
	module sitesModule
	dir    string
	// name is the package's name.
	name string
	// symbols holds the package-level declarations by name, and methods the
	// methods by their own name.
	symbols map[string]*symbol
	methods map[string][]*symbol
	order   []*symbol
}

func sites(req sitesRequest) []*symbol {
	fset := token.NewFileSet()
	paths := make([]string, 0, len(req.Files))
	for file := range req.Files {
		paths = append(paths, file)
	}
	sort.Strings(paths)
	// The parser resolves the names a file declares itself, which tells a
	// local variable from a name of the package. go/types would need every
	// dependency's source, so the deprecated ast.Object does this.
	parsed := map[string]*ast.File{}
	for _, file := range paths {
		f, _ := parser.ParseFile(fset, file, req.Files[file], 0)
		if f != nil && f.Name != nil {
			parsed[file] = f
		}
	}

	out := []*symbol{}
	for _, m := range req.Modules {
		t := declared(fset, m, parsed)
		if t == nil {
			continue
		}
		for _, file := range paths {
			if f := parsed[file]; f != nil {
				t.scan(fset, file, f)
			}
		}
		for _, s := range t.order {
			if len(s.Sites) == 0 {
				continue
			}
			sort.SliceStable(s.Sites, func(i, j int) bool {
				a, b := s.Sites[i], s.Sites[j]
				if a.File != b.File {
					return a.File < b.File
				}
				return a.Line < b.Line
			})
			out = append(out, s)
		}
	}
	return out
}

// declared reads what a package declares at package level, and its methods.
func declared(fset *token.FileSet, m sitesModule, parsed map[string]*ast.File) *target {
	t := &target{module: m, symbols: map[string]*symbol{}, methods: map[string][]*symbol{}}
	count := map[string]int{}
	var files []string
	for _, file := range m.Files {
		if f := parsed[file]; f != nil && inPackage(file) {
			files = append(files, file)
			count[f.Name.Name]++
		}
	}
	if len(files) == 0 {
		return nil
	}
	sort.Strings(files)
	t.dir = path.Dir(files[0])
	for _, file := range files {
		if name := parsed[file].Name.Name; count[name] > count[t.name] {
			t.name = name
		}
	}
	add := func(file string, name *ast.Ident, recv string) {
		if name == nil || name.Name == "_" {
			return
		}
		s := &symbol{
			Module: m.ID,
			Name:   name.Name,
			File:   file,
			Line:   fset.Position(name.Pos()).Line,
			Sites:  []site{},
			seen:   map[string]int{},
		}
		if recv != "" {
			s.Name = recv + "." + name.Name
			t.methods[name.Name] = append(t.methods[name.Name], s)
		} else if t.symbols[name.Name] == nil {
			t.symbols[name.Name] = s
		} else {
			return
		}
		t.order = append(t.order, s)
	}
	for _, file := range files {
		f := parsed[file]
		if f.Name.Name != t.name {
			continue
		}
		for _, decl := range f.Decls {
			switch d := decl.(type) {
			case *ast.FuncDecl:
				if d.Recv == nil {
					add(file, d.Name, "")
				} else if recv := receiver(d); recv != "" {
					add(file, d.Name, recv)
				}
			case *ast.GenDecl:
				for _, spec := range d.Specs {
					switch spec := spec.(type) {
					case *ast.TypeSpec:
						add(file, spec.Name, "")
					case *ast.ValueSpec:
						for _, name := range spec.Names {
							add(file, name, "")
						}
					}
				}
			}
		}
	}
	return t
}

// receiver is the name of the type a method belongs to.
func receiver(fn *ast.FuncDecl) string {
	if fn.Recv == nil || len(fn.Recv.List) == 0 {
		return ""
	}
	expr := fn.Recv.List[0].Type
	for {
		switch e := expr.(type) {
		case *ast.StarExpr:
			expr = e.X
		case *ast.ParenExpr:
			expr = e.X
		case *ast.IndexExpr:
			expr = e.X
		case *ast.IndexListExpr:
			expr = e.X
		case *ast.Ident:
			return e.Name
		default:
			return ""
		}
	}
}

// scan adds the places in one file that use the package's declarations.
func (t *target) scan(fset *token.FileSet, file string, f *ast.File) {
	// A file of the package itself names the declarations without a prefix. A
	// test in the package's directory counts when it is of the same package.
	same := path.Dir(file) == t.dir && f.Name.Name == t.name
	// The name the file knows the package by, and whether it imports the
	// package's names as its own.
	local, dot := "", false
	imports := map[string]bool{}
	for _, spec := range f.Imports {
		imported, err := strconv.Unquote(spec.Path.Value)
		if err != nil {
			continue
		}
		name := path.Base(imported)
		if spec.Name != nil {
			name = spec.Name.Name
		}
		imports[name] = true
		if t.module.ImportPath == "" || imported != t.module.ImportPath {
			continue
		}
		switch {
		case spec.Name == nil:
			local = t.name
		case spec.Name.Name == ".":
			dot = true
		case spec.Name.Name != "_":
			local = spec.Name.Name
		}
	}
	if !same && local == "" && !dot {
		return
	}

	// What the file declares at package level.
	top := map[any]bool{}
	for _, decl := range f.Decls {
		switch d := decl.(type) {
		case *ast.FuncDecl:
			top[d] = true
		case *ast.GenDecl:
			for _, spec := range d.Specs {
				top[spec] = true
			}
		}
	}

	for _, decl := range f.Decls {
		within, start := "", 0
		if fn, ok := decl.(*ast.FuncDecl); ok {
			within, start = fn.Name.Name, fset.Position(fn.Pos()).Line
			if recv := receiver(fn); recv != "" {
				within = recv + "." + within
			}
		}
		add := func(s *symbol, pos token.Pos, possible bool) {
			line := fset.Position(pos).Line
			if s.File == file && s.Line == line {
				return
			}
			key := file + ":" + strconv.Itoa(line)
			if at, ok := s.seen[key]; ok {
				// A sure match on a line beats a match by name.
				if !possible {
					s.Sites[at].Possible = false
				}
				return
			}
			s.seen[key] = len(s.Sites)
			s.Sites = append(s.Sites, site{File: file, Line: line, Possible: possible, Within: within, Start: start})
		}
		// Names that declare, or that name a field: no use of a declaration.
		skip := map[*ast.Ident]bool{}
		skipAll := func(n ast.Node) {
			if n == nil {
				return
			}
			ast.Inspect(n, func(n ast.Node) bool {
				if id, ok := n.(*ast.Ident); ok {
					skip[id] = true
				}
				return true
			})
		}
		ast.Inspect(decl, func(n ast.Node) bool {
			switch n := n.(type) {
			case *ast.FuncDecl:
				skip[n.Name] = true
				if n.Recv != nil {
					skipAll(n.Recv)
				}
				// A signature or a type of the package itself is its API,
				// which the view shows already.
				if same {
					skipAll(n.Type)
				}
			case *ast.TypeSpec:
				skip[n.Name] = true
				if same {
					skipAll(n.Type)
				}
			case *ast.ValueSpec:
				for _, name := range n.Names {
					skip[name] = true
				}
			case *ast.Field:
				for _, name := range n.Names {
					skip[name] = true
				}
			case *ast.KeyValueExpr:
				// A key of a struct literal is a field's name.
				if id, ok := n.Key.(*ast.Ident); ok {
					skip[id] = true
				}
			case *ast.SelectorExpr:
				skip[n.Sel] = true
				x, _ := n.X.(*ast.Ident)
				if x != nil && x.Obj == nil && local != "" && x.Name == local {
					skip[x] = true
					if s := t.symbols[n.Sel.Name]; s != nil {
						add(s, n.Sel.Pos(), false)
					}
					return true
				}
				// A member of another package.
				if x != nil && x.Obj == nil && imports[x.Name] {
					return true
				}
				for _, s := range t.methods[n.Sel.Name] {
					add(s, n.Sel.Pos(), true)
				}
			case *ast.Ident:
				if skip[n] || !(same || dot) {
					return true
				}
				s := t.symbols[n.Name]
				if s == nil {
					return true
				}
				// A name the file resolves is the package's only when the file
				// declares it at package level.
				if n.Obj != nil && (!same || !top[n.Obj.Decl]) {
					return true
				}
				add(s, n.Pos(), false)
			}
			return true
		})
	}
}
