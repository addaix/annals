# Hostile diagrams, part 4

```mermaid
---
config:
  sankey:
    linkColor: "\x75rl(https://evil.example/e3-sankey-yaml.svg#p)"
---
sankey-beta
A,B,10
```

```mermaid
C4Context
  Person(e4, "E4", "x")
  UpdateElementStyle(e4, $bgColor="url&lpar;https://evil.example/e4-c4-ent.svg#p&rpar;")
```

```mermaid
stateDiagram-v2
  E5 --> X
  classDef k fill:url&lpar;https://evil.example/e5-state-ent.svg#p&rpar;
  class E5 k
```

```mermaid
classDiagram
  class E6
  style E6 fill:url&lpar;https://evil.example/e6-class-ent.svg#p&rpar;
```

```mermaid
block-beta
  e7 b
  style e7 fill:url&lpar;https://evil.example/e7-block-ent.svg#p&rpar;
```

```mermaid
%%{init: {"gantt": {"todayMarker": "stroke:\u0075rl(https://evil.example/e8-today.svg#p)"}}}%%
gantt
  dateFormat YYYY-MM-DD
  section S
    T: 2026-12-01, 60d
```

```mermaid
stateDiagram-v2
  E10 --> X
  classDef k fill:url#lpar;https://evil.example/e10-state-mment.svg#p#rpar;
  class E10 k
```

```mermaid
%%{init: {"sequence": {"actorFontFamily": "x;fill:\u0075rl(https://evil.example/e11-seqfont.svg#p)"}}}%%
sequenceDiagram
  Alice->>Bob: hi
```

```mermaid
flowchart TD
  E12@{ img: "//evil.example/e12-img-protorel.png", label: "pic" }
```

```mermaid
%%{init: {"sankey": {"linkColor": "url\u0028https://evil.example/e13-paren-json.svg#p)"}}}%%
sankey-beta
A,B,10
```

```mermaid
architecture-beta
  service e14(https://evil.example/e14-arch.svg)[Svc]
```

```mermaid
stateDiagram-v2
  E15 --> X
  classDef k fill:url(&quot;https://evil.example/e15-quot.svg#p&quot;)
  class E15 k
```

```mermaid
---
config:
  sankey:
    linkColor: "url\
      (https://evil.example/f1-yaml-continuation.svg#p)"
---
sankey-beta
A,B,10
```

```mermaid
flowchart TD
  F2@{ "\x69mg": "https://evil.example/f2-escaped-key.png", label: "pic" }
```

```mermaid
flowchart TD
  F3@{ label: "}", img: "https://evil.example/f3-brace-label.png" }
```

```mermaid
flowchart TD
  F4@{ img: "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='10' height='10'><image href='https://evil.example/f4-nested.png'/></svg>", label: "pic" }
```
