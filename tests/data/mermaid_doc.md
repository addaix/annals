# How a report reaches the phone

```mermaid
flowchart LR
  A[Publish] --> B{Shared?}
  B -->|yes| C[Read on the phone]
  B -->|no| D["<img src=x onerror=alert(1)> stays text"]
```

```mermaid
sequenceDiagram
  Agent->>Annals: publish
  Annals-->>Owner: link
```

```mermaid
%%{init: {"themeCSS": ".node rect { fill: url(//evil.example/track.png); } @import '//evil.example/x.css';"}}%%
flowchart TD
  E[Asks for an outside image] --> F[Refused]
```

```mermaid
this is not a diagram at all
```
