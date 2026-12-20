# Hostile diagrams, part 3

```mermaid
%%{init: {"constructor": {"prototype": {"htmlLabels": true}}, "__proto__": {"htmlLabels": true}}}%%
flowchart TD
  H5["<img src='https://evil.example/h5-proto'>"] --> B[two]
```

```mermaid
%%{init: {"altFontFamily": "x;background-image:url(https://evil.example/h6-alt)"}}%%
flowchart TD
  H6[one] --> B[two]
```

```mermaid
%%{init: {"altFontFamily": "x{} &{position:fixed;top:0;left:0;width:100vw;height:100vh;z-index:99999;background:rgb(1, 2, 3)} y{}"}}%%
flowchart TD
  H7[one] --> B[two]
```

```mermaid
%%{init: {"arrowMarkerAbsolute": true}}%%
flowchart TD
  H10[one] --> B[two]
```

```mermaid
C4Context
  Person(h15, "H15", "x")
  System(sys, "Sys", "y")
  Rel(h15, sys, "Uses")
  UpdateElementStyle(h15, $bgColor="url(https://evil.example/h15-bg.svg#p)", $borderColor="url(https://evil.example/h15-border.svg#p)")
  UpdateRelStyle(h15, sys, $lineColor="url(https://evil.example/h15-line.svg#p)", $textColor="url(https://evil.example/h15-text.svg#p)")
```

```mermaid
%%{init: {"sankey": {"linkColor": "url(https://evil.example/h22-sankey.svg#p)"}}}%%
sankey-beta
A,B,10
B,C,5
```

```mermaid
quadrantChart
  title Q
  x-axis Low --> High
  y-axis Low --> High
  H8: [0.3, 0.6] color: url(https://evil.example/h8-quad.svg#p), radius: 10
```

```mermaid
%%{init: {"gantt": {"fontFamily": "x;background:url(https://evil.example/h11-gantt)"}, "sequence": {"actorFontFamily": "x;background:url(https://evil.example/h12-seq)", "messageFontFamily": "url(https://evil.example/h12b-seq)"}}}%%
sequenceDiagram
  A->>B: hi
```

```mermaid
%%{init: {"fontSize": "1px;background-image:url(https://evil.example/h13-fs)"}}%%
flowchart TD
  H13[one] --> B[two]
```

```mermaid
block-beta
  a b
  style a fill:url(https://evil.example/h17-block)
```

```mermaid
%%{init: {"gantt": {"todayMarker": "stroke:url(https://evil.example/h26-today)"}}}%%
gantt
  dateFormat YYYY-MM-DD
  section S
    T: 2026-12-01, 60d
```

```mermaid
flowchart TD
  H30[one] --> B[two]
  classDef k fill:red} body{outline:9px solid rgb(4, 5, 6)} #zz{color:red
  class H30 k
```

```mermaid
flowchart TD
  H31[one] --> B[two]
  style H31 fill:red;position:fixed;top:0;left:0;width:100vw;height:100vh
```

```mermaid
%%{init: {"themeVariables": {"fontSize": "99999px"}, "fontSize": 99999, "flowchart": {"nodeSpacing": 99999, "rankSpacing": 99999}, "useMaxWidth": false}}%%
flowchart TD
  H32[one] --> B[two]
```

```mermaid
%%{init: {"flowchart": {"useMaxWidth": false}, "gantt": {"useMaxWidth": false}, "sequence": {"useMaxWidth": false, "width": 99999}}}%%
sequenceDiagram
  A->>B: wide
```

```mermaid
gantt
  dateFormat YYYY-MM-DD
  section S
    T: 2000-01-01, 2100-01-01
```

```mermaid
%%{init: {"er": {"fontSize": "x;background:url(https://evil.example/h34-er)"}, "class": {"defaultRenderer": "x"}}}%%
erDiagram
  A ||--o{ B : has
```

```mermaid
%%{init: {"themeVariables": {"background": "url(https://evil.example/h35)"}, "theme": "base"}}%%
pie
  "a": 1
```

```mermaid
flowchart TD
  E1@{ img: "https://evil.example/e1-img.png", label: "pic", pos: "t", h: 60, constraint: "off" }
  E1 --> B[two]
```

```mermaid
%%{init: {"sankey": {"linkColor": "\u0075rl(https://evil.example/e2-sankey-json.svg#p)"}}}%%
sankey-beta
A,B,10
```
