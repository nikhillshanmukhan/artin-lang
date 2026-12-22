"""Experimental native backend for a statically checked typed scalar and homogeneous list subset."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile


class NativeError(ValueError):
    pass


PRELUDE = r'''
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <limits.h>
static uint64_t remaining = UINT64_C(@STEPS@);
static void fail(int line, const char *message) {
    fprintf(stderr, "ARTIN native error: line %d: %s\n", line, message);
    exit(1);
}
static void tick(int line) {
    if (!remaining) fail(line, "execution step limit exceeded");
    --remaining;
}
static int64_t add(int64_t a, int64_t b, int l) {
    if ((b > 0 && a > INT64_MAX-b) || (b < 0 && a < INT64_MIN-b)) fail(l,"integer overflow");
    return a+b;
}
static int64_t sub(int64_t a, int64_t b, int l) {
    if ((b < 0 && a > INT64_MAX+b) || (b > 0 && a < INT64_MIN+b)) fail(l,"integer overflow");
    return a-b;
}
static int64_t mul(int64_t a, int64_t b, int l) {
    if (a > 0 ? (b > 0 ? a > INT64_MAX/b : b < INT64_MIN/a)
              : (a < 0 ? (b > 0 ? a < INT64_MIN/b : b < 0 && a < INT64_MAX/b) : 0))
        fail(l,"integer overflow");
    return a*b;
}
static int64_t mod(int64_t a, int64_t b, int l) {
    if (!b) fail(l,"modulo by zero");
    if (a == INT64_MIN && b == -1) return 0;
    int64_t r = a % b;
    return r && ((r < 0) != (b < 0)) ? r+b : r;
}
static int64_t count(int64_t n, int l) {
    if (n < 0) fail(l,"repeat count cannot be negative");
    return n;
}
'''


# Heap objects are process-owned and bounded. Scalar values and function frames
# are automatic C storage; returned text/list references remain valid until exit.
OBJECTS = r'''
#include <string.h>
#include <stddef.h>
typedef struct { const char *data; size_t len; } Text;
typedef union { int64_t i; Text s; } Cell;
typedef struct { size_t len, cap; Cell *items; } List;
typedef struct Allocation { struct Allocation *next; void *data; } Allocation;
static Allocation *allocations;
static size_t allocated;
static unsigned depth;
static void cleanup(void) {
    while (allocations) {
        Allocation *old = allocations;
        allocations = old->next;
        free(old->data); free(old);
    }
}
static void *allocate(size_t n, int l) {
    const size_t limit = 64u * 1024u * 1024u;
    if (n > limit - allocated || sizeof(Allocation) > limit - allocated - n)
        fail(l,"native heap limit exceeded");
    Allocation *a = malloc(sizeof *a);
    if (!a) fail(l,"out of memory");
    a->data = malloc(n ? n : 1);
    if (!a->data) { free(a); fail(l,"out of memory"); }
    a->next = allocations; allocations = a;
    allocated += n + sizeof *a;
    return a->data;
}
static Text text(const char *p, size_t n) { Text t = {p,n}; return t; }
static Text concat(Text a, Text b, int l) {
    if (a.len > SIZE_MAX-b.len) fail(l,"text too large");
    char *p = allocate(a.len+b.len,l);
    memcpy(p,a.data,a.len); memcpy(p+a.len,b.data,b.len);
    return text(p,a.len+b.len);
}
static int text_equal(Text a, Text b) {
    return a.len == b.len && memcmp(a.data,b.data,a.len)==0;
}
static int64_t text_length(Text t) {
    int64_t n = 0;
    for (size_t i=0; i<t.len; i++) if (((unsigned char)t.data[i]&0xc0)!=0x80) n++;
    return n;
}
static size_t index_of(int64_t i, size_t n, int l) {
    if (i<0) i += (int64_t)n;
    if (i<0 || (uint64_t)i>=n) fail(l,"index out of range");
    return (size_t)i;
}
static Text text_index(Text t, int64_t i, int l) {
    size_t wanted=index_of(i,(size_t)text_length(t),l), start=0;
    for (size_t k=0;k<wanted;k++) {
        start++;
        while (start<t.len && ((unsigned char)t.data[start]&0xc0)==0x80) start++;
    }
    size_t end=start+1;
    while (end<t.len && ((unsigned char)t.data[end]&0xc0)==0x80) end++;
    return text(t.data+start,end-start);
}
static List *list_new(size_t n, int l) {
    if (n > SIZE_MAX/sizeof(Cell)) fail(l,"list too large");
    List *p=allocate(sizeof *p,l);
    p->len=n; p->cap=n; p->items=allocate(n*sizeof(Cell),l); return p;
}
static List *list_copy(List *p,int l) {
    List *q=list_new(p->len,l); memcpy(q->items,p->items,p->len*sizeof(Cell)); return q;
}
static List *list_concat(List *a,List *b,int l) {
    if (a->len>SIZE_MAX-b->len) fail(l,"list too large");
    List *p=list_new(a->len+b->len,l);
    memcpy(p->items,a->items,a->len*sizeof(Cell));
    memcpy(p->items+a->len,b->items,b->len*sizeof(Cell)); return p;
}
static int list_equal(List *a,List *b,int kind) {
    if (a->len!=b->len) return 0;
    for (size_t i=0;i<a->len;i++)
        if (kind==2 ? !text_equal(a->items[i].s,b->items[i].s) : a->items[i].i!=b->items[i].i) return 0;
    return 1;
}
static void print_text(Text t,int quoted) {
    if (!quoted) { fwrite(t.data,1,t.len,stdout); return; }
    putchar('"');
    for (size_t i=0;i<t.len;i++) {
        unsigned char c=(unsigned char)t.data[i];
        switch(c) {
        case '"': fputs("\\\"",stdout); break;
        case '\\': fputs("\\\\",stdout); break;
        case '\b': fputs("\\b",stdout); break;
        case '\f': fputs("\\f",stdout); break;
        case '\n': fputs("\\n",stdout); break;
        case '\r': fputs("\\r",stdout); break;
        case '\t': fputs("\\t",stdout); break;
        default: if(c<32) printf("\\u%04x",(unsigned)c); else putchar(c);
        }
    }
    putchar('"');
}
static void print_list(List *p,int kind) {
    putchar('[');
    for (size_t i=0;i<p->len;i++) {
        if(i) fputs(", ",stdout);
        if(kind==2) print_text(p->items[i].s,1);
        else if(kind==1) fputs(p->items[i].i?"true":"false",stdout);
        else printf("%" PRId64,p->items[i].i);
    }
    putchar(']');
}
static void list_reserve(List *p,size_t n,int l) {
    if(n<=p->cap) return;
    size_t cap=p->cap ? p->cap : 1;
    while(cap<n) {
        if(cap>SIZE_MAX/2) fail(l,"list too large");
        cap*=2;
    }
    if(cap>SIZE_MAX/sizeof(Cell)) fail(l,"list too large");
    Cell *data=allocate(cap*sizeof(Cell),l);
    memcpy(data,p->items,p->len*sizeof(Cell)); p->items=data; p->cap=cap;
}
static int64_t list_append(List *p,Cell v,int l) {
    list_reserve(p,p->len+1,l); p->items[p->len++]=v; return 0;
}
static Cell list_pop(List *p,int l) {
    if(!p->len) fail(l,"pop from empty list"); return p->items[--p->len];
}
typedef struct { List *keys; List *values; } Dict;
static Dict *dict_new(int l) {
    Dict *d=allocate(sizeof *d,l); d->keys=list_new(0,l); d->values=list_new(0,l); return d;
}
static size_t dict_find(Dict *d,Text k) {
    for(size_t i=0;i<d->keys->len;i++) if(text_equal(d->keys->items[i].s,k)) return i;
    return d->keys->len;
}
static Cell dict_get(Dict *d,Text k,int l) {
    size_t i=dict_find(d,k); if(i==d->keys->len) fail(l,"dictionary key not found");
    return d->values->items[i];
}
static int64_t dict_set(Dict *d,Text k,Cell v,int l) {
    size_t i=dict_find(d,k);
    if(i==d->keys->len) {
        list_append(d->keys,(Cell){.s=k},l); list_append(d->values,v,l);
    } else d->values->items[i]=v;
    return 0;
}
static int dict_equal(Dict *a,Dict *b,int kind) {
    if(a->keys->len!=b->keys->len) return 0;
    for(size_t i=0;i<a->keys->len;i++) {
        size_t j=dict_find(b,a->keys->items[i].s);
        if(j==b->keys->len) return 0;
        Cell x=a->values->items[i],y=b->values->items[j];
        if(kind==2 ? !text_equal(x.s,y.s) : x.i!=y.i) return 0;
    }
    return 1;
}
static void print_dict(Dict *d,int kind) {
    putchar('{');
    for(size_t i=0;i<d->keys->len;i++) {
        if(i) fputs(", ",stdout);
        print_text(d->keys->items[i].s,1); fputs(": ",stdout);
        if(kind==2) print_text(d->values->items[i].s,1);
        else if(kind==1) fputs(d->values->items[i].i?"true":"false",stdout);
        else printf("%" PRId64,d->values->items[i].i);
    }
    putchar('}');
}
static void enter(int l) { if (++depth>256) fail(l,"native recursion depth exceeded"); }
'''


class CEmitter:
    SCALARS = ("integer", "boolean", "text")

    def __init__(self):
        self.lines, self.functions, self.definitions = [], {}, []
        self.scopes = [{}]
        self.serial = 0
        self.return_type = None
        self.classes = {}
        self.owner = None

    def error(self, line, message):
        raise NativeError(f"line {line}: {message}")

    def emit(self, s):
        self.lines.append("    " * len(self.scopes) + s)

    def fresh(self):
        self.serial += 1
        return f"v{self.serial}"

    def lookup(self, name):
        return next((scope[name] for scope in reversed(self.scopes) if name in scope), None)

    def require(self, actual, expected, line):
        if actual != expected and not (expected in ("list","dictionary") and actual.startswith(expected+":")):
            self.error(line, f"native backend expects {expected}, got {actual}")

    def ctype(self, typ):
        if typ.startswith("obj:"): return self.classes[typ[4:]]["cname"]+" *"
        if typ.startswith("dictionary:"): return "Dict *"
        return "Text" if typ=="text" else "List *" if typ.startswith("list:") else "int64_t"

    def kind(self, typ):
        return self.SCALARS.index(typ.split(":")[-1])

    def cell(self, typ):
        return "s" if typ=="text" else "i"

    def temp(self, typ, value):
        name=self.fresh()
        self.emit(f"{self.ctype(typ)} {name} = {value};")
        return typ,name

    def value(self,node):
        typ,v=self.expr(node)
        return self.temp(typ,v)

    def expr(self, node):
        tag, line, *a = node
        if tag == "literal":
            v = a[0]
            if v is None: return "null","0"
            if type(v) is bool:
                return "boolean", str(int(v))
            if type(v) is int and 0 <= v <= (1 << 63)-1:
                return "integer", f"INT64_C({v})"
            if type(v) is str:
                raw=v.encode("utf-8")
                escaped="".join(f"\\{b:03o}" for b in raw)
                return "text",f'text("{escaped}",{len(raw)})'
            self.error(line, "native literals support signed 64-bit integers, booleans and text")
        if tag == "name":
            entry = self.lookup(a[0])
            if entry is None:
                self.error(line, f"undefined native variable '{a[0]}'")
            return entry[:2]
        if tag == "list":
            if not a[0]:
                self.error(line,"native lists require at least one scalar element")
            values=[self.value(x) for x in a[0]]
            typ=values[0][0]
            if typ not in self.SCALARS: self.error(line,"native lists support scalar elements")
            var=self.fresh()
            self.emit(f"List *{var}=list_new({len(values)},{line});")
            for i,(t,v) in enumerate(values):
                self.require(t,typ,line)
                self.emit(f"{var}->items[{i}].{self.cell(typ)}={v};")
            return "list:"+typ,var
        if tag == "dict":
            if not a[0]: self.error(line,"native dictionaries require at least one scalar value")
            var=self.fresh(); self.emit(f"Dict *{var}=dict_new({line});")
            typ=None
            for key,value in a[0]:
                kt,k=self.value(key); self.require(kt,"text",line)
                vt,v=self.value(value)
                if vt not in self.SCALARS: self.error(line,"native dictionary values must be scalar")
                if typ is None: typ=vt
                self.require(vt,typ,line)
                self.emit(f"dict_set({var},{k},(Cell){{.{self.cell(typ)}={v}}},{line});")
            return "dictionary:"+typ,var
        if tag == "index":
            typ,v=self.value(a[0])
            kt,k=self.value(a[1])
            if typ.startswith("dictionary:"):
                self.require(kt,"text",line)
                elem=typ.split(":")[1]
                return elem,f"dict_get({v},{k},{line}).{self.cell(elem)}"
            self.require(kt,"integer",line)
            if typ=="text": return "text",f"text_index({v},{k},{line})"
            if typ.startswith("list:"):
                elem=typ[5:]
                return elem,f"{v}->items[index_of({k},{v}->len,{line})].{self.cell(elem)}"
            self.error(line,"native indexing expects text or list")
        if tag == "member":
            typ,v=self.value(a[0]); ft,field,_=self.member_field(typ,a[1],line)
            return ft,f"{v}->{field}"
        if tag == "call":
            if a[0][0]=="member":
                receiver,name=a[0][2:]
                typ,v=self.value(receiver)
                if not typ.startswith("obj:"): self.error(line,"native method expects an object")
                cls=typ[4:]
                if name.startswith("_") and self.owner!=cls: self.error(line,f"private native method '{name}'")
                entry=self.classes[cls]["methods"].get(name)
                if not entry: self.error(line,f"unknown native method '{name}'")
                cname,types,ret=entry
                args=[self.value(x) for x in a[1]]
                if len(args)!=len(types): self.error(line,f"wrong number of arguments to '{name}'")
                for (t,_),expected in zip(args,types): self.require(t,expected,line)
                return ret,f"{cname}({','.join([v]+[r for _,r in args])})"
            if a[0][0]!="name": self.error(line,"native calls require a named function")
            name=a[0][2]
            if self.lookup(name): self.error(line,f"'{name}' is a variable, not a native function")
            args=[self.value(x) for x in a[1]]
            if name=="length" and name not in self.functions:
                if len(args)!=1: self.error(line,"length expects one argument")
                typ,v=args[0]
                if typ=="text": return "integer",f"text_length({v})"
                if typ.startswith("list:"): return "integer",f"(int64_t){v}->len"
                if typ.startswith("dictionary:"): return "integer",f"(int64_t){v}->keys->len"
                self.error(line,"length expects text, list or dictionary")
            if name in ("append","pop","keys") and name not in self.functions:
                if not args: self.error(line,f"{name} expects arguments")
                typ,v=args[0]
                if name=="keys":
                    if len(args)!=1 or not typ.startswith("dictionary:"): self.error(line,"keys expects dictionary")
                    return "list:text",f"list_copy({v}->keys,{line})"
                if not typ.startswith("list:"): self.error(line,f"{name} expects list")
                elem=typ[5:]
                if name=="pop":
                    if len(args)!=1: self.error(line,"pop expects one argument")
                    return elem,f"list_pop({v},{line}).{self.cell(elem)}"
                if len(args)!=2: self.error(line,"append expects two arguments")
                rt,r=args[1]; self.require(rt,elem,line)
                return "null",f"list_append({v},(Cell){{.{self.cell(elem)}={r}}},{line})"
            if name in self.classes:
                meta=self.classes[name]; types=meta.get("types",[])
                if len(args)!=len(types): self.error(line,f"wrong number of constructor arguments to '{name}'")
                for (t,_),expected in zip(args,types): self.require(t,expected,line)
                return "obj:"+name,f"{meta['ctor']}({','.join(v for _,v in args)})"
            entry=self.functions.get(name)
            if not entry: self.error(line,f"unknown native function '{name}'")
            cname,types,ret=entry
            if len(args)!=len(types): self.error(line,f"wrong number of arguments to '{name}'")
            for (typ,_),expected in zip(args,types): self.require(typ,expected,line)
            return ret,f"{cname}({','.join(v for _,v in args)})"
        if tag == "unary":
            if a[0] == "-" and a[1][0] == "literal" and type(a[1][2]) is int and a[1][2] == 1 << 63:
                return "integer", "INT64_MIN"
            typ, v = self.expr(a[1])
            self.require(typ, "boolean" if a[0] == "not" else "integer", line)
            return typ, {"not":f"(!({v}))", "+":v, "-":f"sub(0,{v},{line})"}[a[0]]
        if tag == "binary":
            op=a[0]
            lt,l=self.value(a[1])
            if op in ("and","or"):
                self.require(lt,"boolean",line)
                self.emit(f"if ({l if op=='and' else '!'+l}) {{")
                rt,r=self.expr(a[2])
                self.require(rt,"boolean",line)
                self.emit(f"{l} = {r};")
                self.emit("}")
                return "boolean",l
            rt,r=self.value(a[2])
            if op in ("==","!="):
                if lt!=rt: self.error(line,"native equality requires matching types")
                if lt=="text": v=f"text_equal({l},{r})"
                elif lt.startswith("list:"): v=f"list_equal({l},{r},{self.kind(lt)})"
                elif lt.startswith("dictionary:"): v=f"dict_equal({l},{r},{self.kind(lt)})"
                else: v=f"({l} == {r})"
                return "boolean",f"!({v})" if op=="!=" else v
            if op=="+" and lt==rt=="text": return "text",f"concat({l},{r},{line})"
            if op=="+" and lt==rt and lt.startswith("list:"): return lt,f"list_concat({l},{r},{line})"
            self.require(lt,"integer",line)
            self.require(rt,"integer",line)
            if op in ("<",">","<=",">="): return "boolean",f"({l} {op} {r})"
            if op in ("+","-","*","%"):
                func={"+":"add","-":"sub","*":"mul","%":"mod"}[op]
                return "integer",f"{func}({l},{r},{line})"
        self.error(line,f"unsupported native expression '{tag}'")

    def block(self,nodes):
        self.scopes.append({})
        for node in nodes: self.statement(node)
        self.scopes.pop()

    def function(self,node):
        _,line,name,params,types,ret,body=node
        if name in self.functions or name in self.classes or self.lookup(name) or name=="length":
            self.error(line,f"duplicate or reserved native function '{name}'")
        if ret not in self.SCALARS or any(t not in self.SCALARS for t in types):
            self.error(line,"native functions require integer, boolean or text parameter and return annotations")
        cname=self.fresh()
        self.functions[name]=(cname,types,ret)
        self.emit_function(cname,params,types,ret,body,line)

    def member_field(self,typ,name,line):
        if not typ.startswith("obj:"): self.error(line,"native member expects an object")
        owner=typ[4:]
        if name.startswith("_") and self.owner!=owner:
            self.error(line,f"private native member '{name}'")
        entry=self.classes[owner]["fields"].get(name)
        if not entry: self.error(line,f"unknown native field '{name}'")
        return entry

    def method_signature(self, cname, types, ret, owner=None):
        args=([self.classes[owner]["cname"]+" *"] if owner else [])+[self.ctype(t) for t in types]
        return f"static {self.ctype(ret)} {cname}({', '.join(args) or 'void'});"

    def class_definition(self,node):
        _,line,name,base,fields,methods=node
        if base[0]!="literal" or base[2] is not None:
            self.error(line,"native inheritance is not supported")
        if name in self.classes or name in self.functions or self.lookup(name):
            self.error(line,f"duplicate native class '{name}'")
        cname=self.fresh(); ctor=self.fresh()
        meta={"cname":cname,"ctor":ctor,"fields":{},"methods":{}}
        self.classes[name]=meta
        field_lines=[]
        for field,typ,const,initializer in fields:
            if field in meta["fields"] or typ not in self.SCALARS:
                self.error(line,"native fields require unique names and scalar annotations")
            cfield=self.fresh()
            meta["fields"][field]=(typ,cfield,const)
            field_lines.append(f"{self.ctype(typ)} {cfield};")
        self.definitions.append(f"typedef struct {{ {' '.join(field_lines) or 'int unused;'} }} {cname};")
        for method,params,types,ret,body in methods:
            ret=("null" if method=="init" and ret is None else ret)
            if method in meta["methods"] or method in meta["fields"]:
                self.error(line,"native methods cannot overload or conflict with a field")
            if ret not in self.SCALARS+("null",) or any(t not in self.SCALARS for t in types):
                self.error(line,"native methods require scalar annotations and a scalar or null return")
            if method=="init" and ret!="null": self.error(line,"native constructor must return null")
            cm=self.fresh()
            meta["methods"][method]=(cm,types,ret)
            self.definitions.append(self.method_signature(cm,types,ret,name))
        init=meta["methods"].get("init")
        meta["types"]=init[1] if init else []
        self.definitions.append(f"static {cname} *{ctor}({', '.join(self.ctype(t) for t in meta['types']) or 'void'});")
        for method,params,types,ret,body in methods:
            cm,_,ret=meta["methods"][method]
            self.emit_function(cm,params,types,ret,body,line,owner=name)
        saved_lines,saved_scopes,saved_ret,saved_owner=self.lines,self.scopes,self.return_type,self.owner
        self.lines,self.scopes,self.return_type,self.owner=[],[{}],None,name
        args=[(self.ctype(t),self.fresh()) for t in meta["types"]]
        instance=self.fresh()
        self.emit(f"enter({line});")
        self.emit(f"{cname} *{instance}=allocate(sizeof({cname}),{line});")
        for field,typ,const,initializer in fields:
            actual,value=self.value(initializer)
            self.require(actual,typ,line)
            self.emit(f"{instance}->{meta['fields'][field][1]}={value};")
        if init:
            self.emit(f"{init[0]}({','.join([instance]+[v for _,v in args])});")
        self.emit(f"--depth; return {instance};")
        signature=', '.join(f"{t} {v}" for t,v in args) or 'void'
        self.definitions.append(f"static {cname} *{ctor}({signature}) {{\n"+"\n".join(self.lines)+"\n}")
        self.lines,self.scopes,self.return_type,self.owner=saved_lines,saved_scopes,saved_ret,saved_owner

    def emit_function(self,cname,params,types,ret,body,line,owner=None):
        saved_lines,saved_scopes,saved_ret,saved_owner=self.lines,self.scopes,self.return_type,self.owner
        self.lines,self.scopes,self.return_type,self.owner=[],[{}],ret,owner
        args=[]
        if owner:
            var=self.fresh()
            self.scopes[0]["self"]=("obj:"+owner,var,True)
            args.append(f"{self.ctype('obj:'+owner)} {var}")
        for n,t in zip(params,types):
            var=self.fresh()
            self.scopes[0][n]=(t,var,False)
            args.append(f"{self.ctype(t)} {var}")
        self.emit(f"enter({line});")
        for stmt in body: self.statement(stmt)
        if ret!="null": self.emit(f'fail({line},"native function ended without return");')
        self.emit("--depth; return "+("text(\"\",0)" if ret=="text" else "0")+";")
        self.definitions.append(f"static {self.ctype(ret)} {cname}({', '.join(args) or 'void'}) {{\n"+"\n".join(self.lines)+"\n}")
        self.lines,self.scopes,self.return_type,self.owner=saved_lines,saved_scopes,saved_ret,saved_owner

    def statement(self,node):
        tag,line,*a=node
        self.emit(f"tick({line});")
        if tag in ("assign","declare"):
            if tag=="declare":
                name,annotation,constant,value=a
                if name in self.scopes[-1]: self.error(line,f"duplicate variable '{name}'")
                existing=None
            else:
                name,value=a
                annotation,constant=None,False
                existing=self.lookup(name)
            if name in self.functions or name in self.classes: self.error(line,f"cannot replace native definition '{name}'")
            typ,v=self.expr(value)
            if annotation is not None: self.require(typ,"obj:"+annotation if annotation in self.classes else annotation,line)
            if existing:
                self.require(typ,existing[0],line)
                if existing[2]: self.error(line,f"cannot assign to constant '{name}'")
                self.emit(f"{existing[1]} = {v};")
            else:
                var=self.fresh()
                self.scopes[-1][name]=(typ,var,constant)
                # const is enforced statically; pointer constness is not deep freeze.
                self.emit(f"{self.ctype(typ)} {var} = {v};")
        elif tag=="show":
            typ,v=self.expr(a[0])
            if typ=="text": self.emit(f"print_text({v},0); putchar(10);")
            elif typ.startswith("list:"): self.emit(f"print_list({v},{self.kind(typ)}); putchar(10);")
            elif typ.startswith("dictionary:"): self.emit(f"print_dict({v},{self.kind(typ)}); putchar(10);")
            elif typ.startswith("obj:"): self.emit(f'(void)({v}); puts("<{typ[4:]} object>");')
            elif typ=="null": self.emit(f'(void)({v}); puts("null");')
            elif typ=="boolean": self.emit(f'puts(({v}) ? "true" : "false");')
            else: self.emit(f'printf("%" PRId64 "\\n", (int64_t)({v}));')
        elif tag=="setmember":
            typ,v=self.value(a[0]); ft,field,const=self.member_field(typ,a[1],line)
            if const: self.error(line,f"cannot assign to constant field '{a[1]}'")
            rt,r=self.value(a[2]); self.require(rt,ft,line)
            self.emit(f"{v}->{field}={r};")
        elif tag=="setindex":
            typ,v=self.value(a[0]); kt,k=self.value(a[1]); rt,r=self.value(a[2])
            if typ.startswith("dictionary:"):
                self.require(kt,"text",line); self.require(rt,typ.split(":")[1],line)
                self.emit(f"dict_set({v},{k},(Cell){{.{self.cell(rt)}={r}}},{line});")
            elif typ.startswith("list:"):
                self.require(kt,"integer",line); self.require(rt,typ[5:],line)
                self.emit(f"{v}->items[index_of({k},{v}->len,{line})].{self.cell(rt)} = {r};")
            else: self.error(line,"native indexed assignment expects list or dictionary")
        elif tag=="if":
            typ,cond=self.expr(a[0]); self.require(typ,"boolean",line)
            self.emit(f"if ({cond}) {{"); self.block(a[1]); self.emit("} else {"); self.block(a[2]); self.emit("}")
        elif tag=="while":
            self.emit("while (1) {")
            self.scopes.append({})
            typ,cond=self.expr(a[0]); self.require(typ,"boolean",line)
            self.emit(f"if (!({cond})) break;")
            self.emit(f"tick({line});")
            self.block(a[1])
            self.scopes.pop(); self.emit("}")
        elif tag=="repeat":
            typ,n=self.expr(a[0]); self.require(typ,"integer",line)
            var=self.fresh()
            self.emit(f"for (int64_t {var}=count({n},{line}); {var}>0; --{var}) {{")
            self.emit(f"    tick({line});"); self.block(a[1]); self.emit("}")
        elif tag=="for":
            name,iterable,body=a
            typ,v=self.value(iterable)
            if typ.startswith("dictionary:"):
                typ,v="list:text",f"{v}->keys"
            if not typ.startswith("list:"): self.error(line,"native for expects list or dictionary")
            elem=typ[5:]
            _,copy=self.temp(typ,f"list_copy({v},{line})")
            i=self.fresh(); var=self.fresh()
            self.emit(f"for (size_t {i}=0; {i}<{copy}->len; ++{i}) {{")
            self.scopes.append({name:(elem,var,False)})
            self.emit(f"tick({line});")
            self.emit(f"{self.ctype(elem)} {var}={copy}->items[{i}].{self.cell(elem)};")
            for stmt in body: self.statement(stmt)
            self.scopes.pop(); self.emit("}")
        elif tag=="return" and self.return_type:
            typ,v=self.value(a[0]); self.require(typ,self.return_type,line)
            self.emit(f"--depth; return {v};")
        elif tag=="expr":
            typ,v=self.expr(a[0]); self.emit(f"(void)({v});")
        elif tag in ("break","continue"): self.emit(f"{tag};")
        else: self.error(line,f"unsupported native statement '{tag}'")

    def generate(self,tree,max_steps):
        if not 1<=max_steps<=(1<<64)-1:
            raise NativeError("native max steps must fit an unsigned 64-bit integer")
        for node in tree:
            if node[0]=="fun":
                self.function(node)
            elif node[0]=="class":
                self.class_definition(node)
            else: self.statement(node)
        return PRELUDE.replace("@STEPS@",str(max_steps))+OBJECTS+"\n"+"\n".join(self.definitions)+"\nint main(void) {\n    if (atexit(cleanup)!=0) return 1;\n"+"\n".join(self.lines)+"\n    return 0;\n}\n"


def build_native(tree, target, *, compiler=None, emit_c=False, max_steps=1000000):
    target = Path(target).resolve()
    source = CEmitter().generate(tree, max_steps)
    if emit_c:
        target.write_text(source, encoding="utf-8")
        return target
    executable = shutil.which(compiler) if compiler else next((p for name in ("cc","gcc","clang") if (p := shutil.which(name))), None)
    if not executable:
        raise NativeError("C compiler not found; install GCC or Clang, or use --emit-c")
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        c_path = Path(folder) / "program.c"
        output_path = Path(folder) / ("program.exe" if os.name == "nt" else "program")
        c_path.write_text(source, encoding="utf-8")
        try:
            result = subprocess.run([executable, "-std=c99", "-O2", str(c_path), "-o", str(output_path)],
                                    capture_output=True, text=True, errors="replace", timeout=120)
        except subprocess.TimeoutExpired:
            raise NativeError("C compiler timed out") from None
        if result.returncode:
            raise NativeError(f"C compiler failed: {result.stderr.strip()[:4000]}")
        os.replace(output_path, target)
    return target
