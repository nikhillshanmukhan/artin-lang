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
#include <math.h>
#include <string.h>
#include <float.h>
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
static double finite(double v,int l) {
    if(!isfinite(v)) fail(l,"non-finite decimal result");
    return v;
}
static double divide(double a,double b,int l) {
    if(b==0.0) fail(l,"division by zero"); return finite(a/b,l);
}
static double decimal_mod(double a,double b,int l) {
    if(b==0.0) fail(l,"modulo by zero");
    double r=fmod(a,b); if(r==0.0) return copysign(0.0,b);
    return (r<0)!=(b<0) ? r+b : r;
}
static int int_decimal_compare(int64_t i,double d) {
    if(d>=0x1p63) return -1;
    if(d< -0x1p63) return 1;
    int64_t whole=(int64_t)d;
    if(i<whole) return -1;
    if(i>whole) return 1;
    return d>(double)whole ? -1 : d<(double)whole ? 1 : 0;
}
static void print_decimal(double x) {
    char buf[128];
    int precision;
    for(precision=1;precision<=17;precision++) {
        snprintf(buf,sizeof buf,"%.*g",precision,x);
        if(strtod(buf,NULL)==x) break;
    }
    char *e=strchr(buf,'e');
    if(!e) e=strchr(buf,'E');
    if(e) {
        int exponent=atoi(e+1);
        if(exponent>=-4 && exponent<16) {
            int decimals=precision-1-exponent;
            snprintf(buf,sizeof buf,"%.*f",decimals>0?decimals:0,x);
        } else {
            *e=0;
            printf("%se%+03d",buf,exponent);
            return;
        }
    }
    if(!strchr(buf,'.')) printf("%s.0",buf); else fputs(buf,stdout);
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
typedef union { int64_t i; Text s; double d; } Cell;
typedef struct { unsigned class_id; const char *name; Cell fields[]; } Object;
typedef struct { size_t len, cap; Cell *items; } List;
typedef union Allocation Allocation;
union Allocation {
    struct { Allocation *next,*prev; size_t size; } h;
    long double align;
    void *ptr;
};
static Allocation *allocations;
static size_t allocated;
static unsigned depth;
static void cleanup(void) {
    while (allocations) {
        Allocation *old=allocations;
        allocations=old->h.next; free(old);
    }
}
static void *allocate(size_t n,int l) {
    const size_t limit=@HEAP@u*1024u*1024u;
    if(!n) n=1;
    if(n>limit-allocated || sizeof(Allocation)>limit-allocated-n)
        fail(l,"native heap limit exceeded");
    Allocation *a=malloc(sizeof *a+n);
    if(!a) fail(l,"out of memory");
    a->h.next=allocations; a->h.prev=NULL; a->h.size=n+sizeof *a;
    if(allocations) allocations->h.prev=a;
    allocations=a; allocated+=a->h.size;
    return a+1;
}
static void release(void *p) {
    Allocation *a=(Allocation*)p-1;
    if(a->h.prev) a->h.prev->h.next=a->h.next;
    else allocations=a->h.next;
    if(a->h.next) a->h.next->h.prev=a->h.prev;
    allocated-=a->h.size; free(a);
}
static Object *object_new(unsigned id,const char *name,size_t n,int l) {
    if(n>(SIZE_MAX-sizeof(Object))/sizeof(Cell)) fail(l,"object too large");
    Object *o=allocate(sizeof(Object)+n*sizeof(Cell),l);
    o->class_id=id; o->name=name; return o;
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
static List *integer_range(int64_t start,int64_t stop,int64_t stride,int l) {
    if(!stride) fail(l,"range step cannot be zero");
    uint64_t n=0;
    if((stride>0 && start<stop) || (stride<0 && start>stop)) {
        uint64_t distance=stride>0 ? (uint64_t)stop-(uint64_t)start : (uint64_t)start-(uint64_t)stop;
        uint64_t width=stride>0 ? (uint64_t)stride : UINT64_C(0)-(uint64_t)stride;
        n=1+(distance-1)/width;
    }
    if(n>remaining || n>SIZE_MAX/sizeof(Cell)) fail(l,"range exceeds execution or allocation limit");
    remaining-=n;
    List *p=list_new((size_t)n,l);
    int64_t value=start;
    for(size_t i=0;i<p->len;i++) {
        p->items[i].i=value;
        if(i+1<p->len) value=add(value,stride,l);
    }
    return p;
}
static int text_contains(Text haystack,Text needle) {
    if(!needle.len) return 1;
    if(needle.len>haystack.len) return 0;
    for(size_t i=0;i<=haystack.len-needle.len;i++)
        if(memcmp(haystack.data+i,needle.data,needle.len)==0) return 1;
    return 0;
}
static int list_contains(List *p,Cell needle,int kind) {
    for(size_t i=0;i<p->len;i++) {
        Cell value=p->items[i];
        if(kind==2 ? text_equal(value.s,needle.s) : kind==3 ? value.d==needle.d : value.i==needle.i) return 1;
    }
    return 0;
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
        if (kind==2 ? !text_equal(a->items[i].s,b->items[i].s) : kind==3 ? a->items[i].d!=b->items[i].d : a->items[i].i!=b->items[i].i) return 0;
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
        else if(kind==3) print_decimal(p->items[i].d);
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
    memcpy(data,p->items,p->len*sizeof(Cell)); release(p->items); p->items=data; p->cap=cap;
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
        if(kind==2 ? !text_equal(x.s,y.s) : kind==3 ? x.d!=y.d : x.i!=y.i) return 0;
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
        else if(kind==3) print_decimal(d->values->items[i].d);
        else printf("%" PRId64,d->values->items[i].i);
    }
    putchar('}');
}
static void enter(int l) { if (++depth>256) fail(l,"native recursion depth exceeded"); }
'''


class CEmitter:
    SCALARS = ("integer", "boolean", "text", "decimal")

    def __init__(self):
        self.lines, self.functions, self.definitions = [], {}, []
        self.scopes = [{}]
        self.serial = 0
        self.return_type = None
        self.classes = {}
        self.dispatchers = {}
        self.owner = None
        self.snapshots = []

    def error(self, line, message):
        raise NativeError(f"line {line}: {message}")

    def emit(self, s):
        self.lines.append("    " * len(self.scopes) + s)

    def fresh(self):
        self.serial += 1
        return f"v{self.serial}"

    def lookup(self, name):
        return next((scope[name] for scope in reversed(self.scopes) if name in scope), None)

    def annotation(self,typ):
        return "obj:"+typ if typ in self.classes else typ

    def valid_type(self,typ,allow_null=False):
        return typ in self.SCALARS or (allow_null and typ=="null") or (isinstance(typ,str) and typ.startswith("obj:") and typ[4:] in self.classes)

    def subclass(self,child,parent):
        while child is not None:
            if child==parent: return True
            child=self.classes[child]["base"]
        return False

    def require(self, actual, expected, line):
        if actual.startswith("obj:") and isinstance(expected,str) and expected.startswith("obj:") and self.subclass(actual[4:],expected[4:]):
            return
        if actual != expected and not (expected in ("list","dictionary") and actual.startswith(expected+":")):
            self.error(line, f"native backend expects {expected}, got {actual}")

    def ctype(self, typ):
        if typ.startswith("obj:"): return "Object *"
        if typ=="decimal": return "double"
        if typ.startswith("dictionary:"): return "Dict *"
        return "Text" if typ=="text" else "List *" if typ.startswith("list:") else "int64_t"

    def kind(self, typ):
        return self.SCALARS.index(typ.split(":")[-1])

    def cell(self, typ):
        return "s" if typ=="text" else "d" if typ=="decimal" else "i"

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
            if type(v) is float:
                import math
                if not math.isfinite(v): self.error(line,"non-finite decimal literal")
                return "decimal",v.hex()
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
                is_super=receiver[0]=="name" and receiver[2]=="super"
                if is_super:
                    if not self.owner or not self.classes[self.owner]["base"] or not self.lookup("self"): self.error(line,"super requires a derived method")
                    typ,v=self.lookup("self")[:2]
                    typ="obj:"+self.classes[self.owner]["base"]
                else: typ,v=self.value(receiver)
                if not typ.startswith("obj:"): self.error(line,"native method expects an object")
                cls=typ[4:]
                entry=self.classes[cls]["methods"].get(name)
                if not entry: self.error(line,f"unknown native method '{name}'")
                cname,types,ret,owner=entry
                if name.startswith("_") and self.owner!=owner: self.error(line,f"private native method '{name}'")
                if not is_super and name!="init" and not name.startswith("_"):
                    cname=self.dispatch(cls,name,line)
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
            if name=="range" and name not in self.functions and name not in self.classes:
                if not 1<=len(args)<=3: self.error(line,"range expects one to three integers")
                for typ,_ in args: self.require(typ,"integer",line)
                values=[v for _,v in args]
                if len(values)==1: values=["0",values[0],"1"]
                elif len(values)==2: values.append("1")
                return "list:integer",f"integer_range({','.join(values)},{line})"
            if name=="contains" and name not in self.functions and name not in self.classes:
                if len(args)!=2: self.error(line,"contains expects two arguments")
                (typ,v),(item,key)=args
                if typ=="text":
                    self.require(item,"text",line)
                    return "boolean",f"text_contains({v},{key})"
                if typ.startswith("dictionary:"):
                    self.require(item,"text",line)
                    return "boolean",f"(dict_find({v},{key})!={v}->keys->len)"
                if typ.startswith("list:"):
                    elem=typ[5:]
                    self.require(item,elem,line)
                    return "boolean",f"list_contains({v},(Cell){{.{self.cell(elem)}={key}}},{self.kind(typ)})"
                self.error(line,"contains expects text, list or dictionary")
            if name in ("abs","sqrt") and name not in self.functions and name not in self.classes:
                if len(args)!=1: self.error(line,f"{name} expects one argument")
                typ,v=args[0]
                if typ not in ("integer","decimal"): self.error(line,f"{name} expects a number")
                if name=="sqrt": return "decimal",f"finite(sqrt((double){v}),{line})"
                if typ=="decimal": return typ,f"fabs({v})"
                return typ,f"({v}<0 ? sub(0,{v},{line}) : {v})"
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
            if typ=="decimal" and a[0] in ("+","-"): return typ,f"({a[0]}({v}))"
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
                mixed_numeric={lt,rt}=={"integer","decimal"}
                both_objects=lt.startswith("obj:") and rt.startswith("obj:")
                if lt!=rt and not (mixed_numeric or both_objects): self.error(line,"native equality requires matching types")
                if mixed_numeric:
                    comparison=f"int_decimal_compare({l},{r})" if lt=="integer" else f"-int_decimal_compare({r},{l})"
                    v=f"({comparison} == 0)"
                elif lt=="text": v=f"text_equal({l},{r})"
                elif lt.startswith("list:"): v=f"list_equal({l},{r},{self.kind(lt)})"
                elif lt.startswith("dictionary:"): v=f"dict_equal({l},{r},{self.kind(lt)})"
                else: v=f"({l} == {r})"
                return "boolean",f"!({v})" if op=="!=" else v
            if op=="+" and lt==rt=="text": return "text",f"concat({l},{r},{line})"
            if op=="+" and lt==rt and lt.startswith("list:"): return lt,f"list_concat({l},{r},{line})"
            if lt in ("integer","decimal") and rt in ("integer","decimal") and (op=="/" or "decimal" in (lt,rt)):
                if op in ("<",">","<=",">="):
                    if lt!=rt:
                        comparison=f"int_decimal_compare({l},{r})" if lt=="integer" else f"-int_decimal_compare({r},{l})"
                        return "boolean",f"({comparison} {op} 0)"
                    return "boolean",f"({l} {op} {r})"
                if op=="/": return "decimal",f"divide({l},{r},{line})"
                if op=="%": return "decimal",f"decimal_mod({l},{r},{line})"
                if op in ("+","-","*"): return "decimal",f"finite({l} {op} {r},{line})"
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
        ret=self.annotation(ret); types=[self.annotation(t) for t in types]
        if not self.valid_type(ret) or any(not self.valid_type(t) for t in types):
            self.error(line,"native functions require integer, boolean or text parameter and return annotations")
        cname=self.fresh()
        self.functions[name]=(cname,types,ret)
        self.emit_function(cname,params,types,ret,body,line)

    def member_field(self,typ,name,line):
        if not typ.startswith("obj:"): self.error(line,"native member expects an object")
        entry=self.classes[typ[4:]]["fields"].get(name)
        if not entry: self.error(line,f"unknown native field '{name}'")
        ft,index,const,owner=entry
        if name.startswith("_") and self.owner!=owner:
            self.error(line,f"private native member '{name}'")
        return ft,f"fields[{index}].{self.cell(ft)}",const

    def method_signature(self,cname,types,ret,owner=None):
        args=(["Object *"] if owner else [])+[self.ctype(t) for t in types]
        return f"static {self.ctype(ret)} {cname}({', '.join(args) or 'void'});"

    def dispatch(self,cls,name,line):
        key=(cls,name)
        if key not in self.dispatchers:
            entry=self.classes[cls]["methods"][name]
            cm,types,ret,owner=entry
            wrapper=self.fresh()
            self.dispatchers[key]=(wrapper,types,ret,line)
            self.definitions.append(self.method_signature(wrapper,types,ret,cls))
        return self.dispatchers[key][0]

    def dispatch_definitions(self):
        result=[]
        for (cls,name),(wrapper,types,ret,line) in self.dispatchers.items():
            params=[f"a{i}" for i in range(len(types))]
            signature=", ".join(["Object *self"]+[f"{self.ctype(t)} {n}" for t,n in zip(types,params)])
            args=",".join(["self"]+params)
            cases=[]
            for candidate,meta in self.classes.items():
                if self.subclass(candidate,cls):
                    cm,_,_,_=meta["methods"][name]
                    cases.append(f"case {meta['id']}: return {cm}({args});")
            fallback="text(\"\",0)" if ret=="text" else "0"
            result.append(f"static {self.ctype(ret)} {wrapper}({signature}) {{ switch(self->class_id) {{ {' '.join(cases)} default: fail({line},\"invalid native receiver\"); }} return {fallback}; }}")
        return result

    def class_definition(self,node):
        _,line,name,base,fields,methods=node
        parent=None
        if base[0]=="name" and base[2] in self.classes: parent=base[2]
        elif base[0]!="literal" or base[2] is not None: self.error(line,"native base class must be declared earlier")
        if name in self.classes or name in self.functions or self.lookup(name):
            self.error(line,f"duplicate native class '{name}'")
        ctor=self.fresh()
        parent_meta=self.classes[parent] if parent else None
        meta={"id":self.serial,"ctor":ctor,"base":parent,
              "fields":dict(parent_meta["fields"]) if parent else {},
              "methods":dict(parent_meta["methods"]) if parent else {},
              "initializers":list(parent_meta["initializers"]) if parent else []}
        self.classes[name]=meta
        for field,typ,const,initializer in fields:
            if field in meta["fields"] or field in meta["methods"] or typ not in self.SCALARS:
                self.error(line,"native fields require unique names and scalar annotations")
            meta["fields"][field]=(typ,len(meta["fields"]),const,name)
            meta["initializers"].append((field,typ,initializer,name))
        local=set()
        for method,params,types,ret,body in methods:
            ret=self.annotation("null" if method=="init" and ret is None else ret)
            types=[self.annotation(t) for t in types]
            if method in local or method in meta["fields"]:
                self.error(line,"native methods cannot overload or conflict with a field")
            if not self.valid_type(ret,allow_null=True) or any(not self.valid_type(t) for t in types):
                self.error(line,"native methods require explicit scalar or class annotations")
            if method=="init" and ret!="null": self.error(line,"native constructor must return null")
            old=meta["methods"].get(method)
            if old and method!="init" and (method.startswith("_") or old[1:3]!=(types,ret)):
                self.error(line,"native override must preserve signature and cannot override a private method")
            cm=self.fresh()
            local.add(method); meta["methods"][method]=(cm,types,ret,name)
            self.definitions.append(self.method_signature(cm,types,ret,name))
        init=meta["methods"].get("init")
        meta["types"]=init[1] if init else []
        self.definitions.append(f"static Object *{ctor}({', '.join(self.ctype(t) for t in meta['types']) or 'void'});")
        for method,params,types,ret,body in methods:
            cm,types,ret,_=meta["methods"][method]
            self.emit_function(cm,params,types,ret,body,line,owner=name)
        saved_lines,saved_scopes,saved_ret,saved_owner=self.lines,self.scopes,self.return_type,self.owner
        self.lines,self.scopes,self.return_type,self.owner=[],[{}],None,name
        args=[(self.ctype(t),self.fresh()) for t in meta["types"]]
        instance=self.fresh()
        self.emit(f"enter({line});")
        self.emit(f'Object *{instance}=object_new({meta["id"]},"{name}",{len(meta["fields"])},{line});')
        for field,typ,initializer,owner in meta["initializers"]:
            self.owner=owner
            actual,value=self.value(initializer)
            self.require(actual,typ,line)
            self.emit(f"{instance}->fields[{meta['fields'][field][1]}].{self.cell(typ)}={value};")
        if init:
            self.emit(f"{init[0]}({','.join([instance]+[v for _,v in args])});")
        self.emit(f"--depth; return {instance};")
        signature=', '.join(f"{t} {v}" for t,v in args) or 'void'
        self.definitions.append(f"static Object *{ctor}({signature}) {{\n"+"\n".join(self.lines)+"\n}")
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
            if annotation is not None: self.require(typ,self.annotation(annotation),line)
            if existing:
                self.require(typ,existing[0],line)
                if existing[2]: self.error(line,f"cannot assign to constant '{name}'")
                self.emit(f"{existing[1]} = {v};")
            else:
                if annotation in self.classes: typ=self.annotation(annotation)
                var=self.fresh()
                self.scopes[-1][name]=(typ,var,constant)
                # const is enforced statically; pointer constness is not deep freeze.
                self.emit(f"{self.ctype(typ)} {var} = {v};")
        elif tag=="show":
            typ,v=self.expr(a[0])
            if typ=="text": self.emit(f"print_text({v},0); putchar(10);")
            elif typ.startswith("list:"): self.emit(f"print_list({v},{self.kind(typ)}); putchar(10);")
            elif typ.startswith("dictionary:"): self.emit(f"print_dict({v},{self.kind(typ)}); putchar(10);")
            elif typ.startswith("obj:"): self.emit(f'printf("<%s object>\\n",({v})->name);')
            elif typ=="decimal": self.emit(f"print_decimal({v}); putchar(10);")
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
            if typ=="text":
                i=self.fresh(); end=self.fresh(); var=self.fresh()
                self.emit(f"for (size_t {i}=0; {i}<{v}.len; ) {{")
                self.scopes.append({name:("text",var,False)})
                self.emit(f"tick({line});")
                self.emit(f"size_t {end}={i}+1;")
                self.emit(f"while ({end}<{v}.len && ((unsigned char){v}.data[{end}]&0xc0)==0x80) ++{end};")
                self.emit(f"Text {var}=text({v}.data+{i},{end}-{i});")
                self.emit(f"{i}={end};")
                for stmt in body: self.statement(stmt)
                self.scopes.pop(); self.emit("}")
                return
            if typ.startswith("dictionary:"):
                typ,v="list:text",f"{v}->keys"
            if not typ.startswith("list:"): self.error(line,"native for expects list, dictionary or text")
            elem=typ[5:]
            _,copy=self.temp(typ,f"list_copy({v},{line})")
            i=self.fresh(); var=self.fresh()
            self.emit(f"for (size_t {i}=0; {i}<{copy}->len; ++{i}) {{")
            self.scopes.append({name:(elem,var,False)})
            self.emit(f"tick({line});")
            self.emit(f"{self.ctype(elem)} {var}={copy}->items[{i}].{self.cell(elem)};")
            self.snapshots.append(copy)
            for stmt in body: self.statement(stmt)
            self.snapshots.pop()
            self.scopes.pop(); self.emit("}")
            self.emit(f"release({copy}->items); release({copy});")
        elif tag=="return" and self.return_type:
            typ,v=self.value(a[0]); self.require(typ,self.return_type,line)
            # The iterator snapshot is private, while referenced text stays process-owned.
            for snapshot in reversed(self.snapshots):
                self.emit(f"release({snapshot}->items); release({snapshot});")
            self.emit(f"--depth; return {v};")
        elif tag=="expr":
            typ,v=self.expr(a[0]); self.emit(f"(void)({v});")
        elif tag in ("break","continue"): self.emit(f"{tag};")
        else: self.error(line,f"unsupported native statement '{tag}'")

    def generate(self,tree,max_steps,heap_mib=64):
        if type(heap_mib) is not int or not 1<=heap_mib<=1024:
            raise NativeError("native heap cap must be 1–1024 MiB")
        if not 1<=max_steps<=(1<<64)-1:
            raise NativeError("native max steps must fit an unsigned 64-bit integer")
        for node in tree:
            if node[0]=="fun":
                self.function(node)
            elif node[0]=="class":
                self.class_definition(node)
            else: self.statement(node)
        return PRELUDE.replace("@STEPS@",str(max_steps))+OBJECTS.replace("@HEAP@",str(heap_mib))+"\n"+"\n".join(self.definitions+self.dispatch_definitions())+"\nint main(void) {\n    if (atexit(cleanup)!=0) return 1;\n"+"\n".join(self.lines)+"\n    return 0;\n}\n"


def build_native(tree, target, *, compiler=None, emit_c=False, max_steps=1000000, heap_mib=64):
    target = Path(target).resolve()
    source = CEmitter().generate(tree, max_steps, heap_mib)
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
            result = subprocess.run([executable, "-std=c99", "-O2", str(c_path), "-o", str(output_path), "-lm"],
                                    capture_output=True, text=True, errors="replace", timeout=120)
        except subprocess.TimeoutExpired:
            raise NativeError("C compiler timed out") from None
        if result.returncode:
            raise NativeError(f"C compiler failed: {result.stderr.strip()[:4000]}")
        os.replace(output_path, target)
    return target
