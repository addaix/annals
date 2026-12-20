# Hostile diagrams, part 2

```mermaid
architecture-beta
  service db(database)[Database]
  service srv(server)[Server]
  db:L -- R:srv
```

```mermaid
mindmap
  root((mind))
    A
    B
```

```mermaid
%%{init: {"themeCSS": "&{background-image:image(\"https://evil.example/b9-image\")} rect{fill:src(\"https://evil.example/b9-src\")} text{cursor:image-set(\"https://evil.example/b9-cursor\" 1x),auto}"}}%%
flowchart TD
  A[one] --> B[two]
```

```mermaid
flowchart TD
  A7[one] --> B7[two]
  classDef k fill:u\72l(https://evil.example/d1-classdef)
  class A7 k
```

```mermaid
flowchart TD
  A7[one] --> B7[two]
  style B7 fill:u\72l(https://evil.example/d2-style)
```

```mermaid
flowchart TD
  A7[one] --> B7[two]
  style B7 fill:u@importrl(https://evil.example/d3-style)
```

```mermaid
flowchart TD
  A7[one] --> B7[two]
  classDef k fill:u@importrl(https://evil.example/d4-classdef)
  class A7 k
```

```mermaid
flowchart TD
  A7[one] --> B7[two]
  linkStyle 0 stroke:u\72l(https://evil.example/d5-link)
```

```mermaid
flowchart TD
  R1[one] --> B[two]
  style R1 fill:url(https://evil.example/r1-flow-style)
```

```mermaid
flowchart TD
  R2[one] --> B[two]
  classDef k fill:url(https://evil.example/r2-flow-classdef)
  class R2 k
```

```mermaid
flowchart TD
  R3[one] --> B[two]
  linkStyle 0 stroke:url(https://evil.example/r3-linkstyle)
```

```mermaid
block-beta
  a b
  style a fill:url(https://evil.example/r4-block)
```

```mermaid
C4Context
  Person(r5, "R5", "x")
  UpdateElementStyle(r5, $bgColor="url(https://evil.example/r5-c4.svg#p)")
```

```mermaid
%%{init: {"sankey": {"linkColor": "url(https://evil.example/r6-sankey.svg#p)"}}}%%
sankey-beta
A,B,10
```

```mermaid
stateDiagram-v2
  R7 --> X
  classDef k fill:url(https://evil.example/r7-state)
  class R7 k
```

```mermaid
classDiagram
  class R8
  style R8 fill:url(https://evil.example/r8-class)
```

```mermaid
flowchart TD
  R9[one] --> B[two]
  style R9 fill:url(https://evil.example/r9.svg#p),stroke:url(https://evil.example/r9b.svg#m)
```

```mermaid
%%{init: {"gantt": {"todayMarker": "stroke:url(https://evil.example/r10-today)"}}}%%
gantt
  dateFormat YYYY-MM-DD
  section S
    T: 2026-12-01, 60d
```

```mermaid
---
config:
  flowchart:
    htmlLabels: true
  htmlLabels: true
  securityLevel: loose
---
flowchart TD
  H1["<img src='https://evil.example/h1-front-html'>"] --> B[two]
```

```mermaid
%%{init: {"class": {"htmlLabels": true}, "state": {"htmlLabels": true}, "sequence": {"htmlLabels": true}, "er": {"htmlLabels": true}}}%%
classDiagram
  class H3 {
    +String x
  }
  H3 : <img src='https://evil.example/h3-class'>
```
