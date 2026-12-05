# Plan2Walk System Architecture

## Purpose

Plan2Walk turns a natural-language brief or an uploaded floor-plan image into a validated 2D layout, builds an interactive 3D walkthrough, and lets the user refine the result through chat. The central design rule is:

> **AI proposes structured facts; deterministic code performs geometry, dimensioning, validation and 3D construction.**

This document follows Section 4 of the proposal and notes where the final implementation differs from the proposed stack.

## System Architecture Diagram

```mermaid
flowchart LR
    U[User] --> FE[Frontend<br/>Chat, upload, 2D plan view,<br/>Three.js orbit and walkthrough]
    FE --> API[FastAPI backend<br/>sessions, jobs, plan storage,<br/>chat and edit endpoints]
    API --> AI[AI layer<br/>LLM layout generator<br/>VLM plan reader<br/>Edit agent<br/>JSON validation and one retry]
    API --> DET[Deterministic services<br/>Wall-graph builder<br/>Geometry validator and repair<br/>Scale and unit conversion<br/>3D scene builder<br/>Edit tool implementations<br/>glTF export]
    AI -->|layout specification<br/>or typed tool call| DET
    DET -->|validated wall graph| API
    DET --> DB[(Database / plan store<br/>layouts, versions, edit history)]
    DET --> FS[(File storage<br/>uploaded images, GLB, renders)]
    API --> INT[Export and sharing<br/>Proposal: Telegram bot<br/>Implementation: SMTP email]
    API --> OBS[Observability<br/>model latency, tokens, cost,<br/>validation results]
    API --> FE
```

## Components

### Frontend

The proposal specifies a Next.js web app with:

- a chat panel for requirements and edit commands,
- an upload control for PNG, JPG or PDF plans,
- a 2D layout view with room names and dimensions,
- a Three.js viewer with orbit and first-person walk modes.

The implementation serves a static HTML/CSS/JavaScript frontend from the FastAPI application. It provides the same user-facing workflow: chat, image upload, 2D plan review, 3D walkthrough, version history, export and email sharing.

### Backend

The proposal specifies a FastAPI service for sessions, job management, layout storage and the chat endpoint, with long AI jobs running as background tasks.

The implementation uses FastAPI for:

- chat generation and chat editing (`/api/chat`),
- image import (`/api/upload`),
- plan listing, retrieval and deletion,
- validation, opening edits and version restore,
- GLB scene generation (`/api/plans/{id}/scene.glb`),
- JSON export and email sharing (`/api/plans/{id}/email`).

Generated plans are stored by `PlanStore`. The proposal names SQLite; the implementation uses JSON plan files plus a `.versions/` directory for persistent version history.

### AI Layer

The AI layer has three responsibilities:

1. **Layout generation** - an LLM converts a requirement description into a compact layout specification containing the plot, rooms, room types, approximate sizes and requested adjacencies.
2. **Plan import** - a vision-language model reads an uploaded plan image and proposes the same kind of structured room program.
3. **Chat edit agent** - an agent interprets a follow-up request and selects a typed tool with arguments, such as renaming a room, adding a door, moving a window, resizing an opening or undoing the last edit.

The proposal specifies Pydantic validation with one retry on every model output. The implementation validates model JSON, retries when the first reading has no usable rooms, repairs truncated JSON where possible, and passes the resulting plan through the deterministic validator.

The primary local models are `qwen2.5:3b` for text and `qwen2.5vl:3b` for vision. `llama3.2` is used as a comparison model in the evaluation. An OpenAI-compatible provider can be enabled with `OPENAI_API_KEY`.

### Deterministic Services

Deterministic services own everything that must be exact:

- building the wall graph from the layout specification,
- snapping vertices to the grid and creating shared walls,
- splitting walls at junctions,
- checking and repairing geometry,
- converting units and scale,
- applying typed edit tools,
- rolling back invalid edits,
- extruding walls, cutting openings and exporting glTF.

The model never writes 3D geometry directly. It proposes rooms and edits; code constructs and checks the scene.

### Database and File Storage

The proposal specifies SQLite for layouts, versions and edit history, with file storage for uploaded images and exports.

The implementation stores plans as JSON files under `data/generated/`, version snapshots under `data/generated/.versions/<plan_id>/`, and generated GLB files through the scene builder. This keeps the prototype simple while preserving the same data responsibilities.

### Integration and Observability

The proposal specifies a Telegram bot that sends the render and the glTF file. The final implementation replaces Telegram with SMTP email sharing: `POST /api/plans/{plan_id}/email` attaches a PNG render and the GLB file.

The evaluation records model latency, token counts, estimated list-price cost, validation outcomes and failure categories for every suite.

## AI Versus Deterministic Code

The following table is adapted from Table 3 of the proposal. It defines the boundary that keeps the system safe and reproducible.

| Responsibility | AI component | Deterministic code |
| --- | --- | --- |
| Understanding requirements | LLM extracts rooms, sizes, adjacencies and preferences from chat | Parsing units (ft, m, marla), checking required fields, asking for missing ones |
| Proposing a layout | LLM proposes room rectangles on a grid inside the plot | Snapping to the grid, building shared walls, junctions and openings |
| Reading an uploaded plan | VLM identifies rooms, labels, walls, doors and windows | Image resizing, contrast normalisation, OCR text hints, file handling |
| Structure checking and repair | Optional: re-propose a corrected region from error messages | All geometry checks; snapping, gap closing, rejecting invalid output |
| Dimensions and scale | None in the core workflow | Scale from the user's known dimension; areas and lengths computed from the wall graph |
| 3D construction | None | Wall extrusion, opening cut-outs, floors, ceilings, glTF export |
| Chat editing | Understands the request and selects the tool and arguments | Executes tools, checks rules, versions and undo |
| Communication | Drafts short captions for shared renders | Sending the render and model file (email in the implementation) |

## Data Model: The Wall Graph

Every design, whether generated from text or imported from an image, is stored in one structure: the **wall graph**. This ensures that the same geometry rules apply to generated plans, imported plans and edits.

```mermaid
classDiagram
    class Plan {
        plan_id
        title
        units
        grid
        wall_height
        plot
    }
    class Vertex {
        x
        y
    }
    class Wall {
        id
        a
        b
        cls
        thickness
        adjacent_rooms
    }
    class Room {
        id
        name
        type
        polygon
        area_m2
    }
    class Opening {
        id
        kind
        wall
        offset
        width
        sill
        height
    }
    Plan "1" --> "*" Vertex
    Plan "1" --> "*" Wall
    Plan "1" --> "*" Room
    Plan "1" --> "*" Opening
    Wall --> Vertex : endpoints a and b
    Opening --> Wall : attached to one wall
```

### Vertices

Vertices are points on a snapping grid. Wall ends that should meet have identical coordinates, which prevents tiny gaps at corners and junctions.

### Walls

Walls are edges between two vertices. Each wall has a class such as `exterior` or `interior`, a thickness, and the rooms on either side. A wall between two rooms exists once and is referenced by both rooms, so a shared boundary is represented by one shared edge.

### Rooms

Rooms are closed loops of wall edges with a type label such as `bedroom`, `bathroom`, `kitchen`, `living_room`, `hall` or `other`. Because neighbouring rooms are built from the same shared edges, gaps and overlaps cannot arise by construction. The implementation also stores a polygon and a computed `area_m2` for rendering and reporting.

### Junctions

Where one wall ends on the middle of another, or two walls cross, code splits the wall at that point and adds a vertex. Every intersection is therefore an explicit shared vertex rather than an implicit crossing.

### Openings

Doors and windows are stored relative to their wall:

- the wall id,
- the offset from the wall start,
- the opening width,
- the sill height,
- the opening height.

Because an opening is attached to a wall rather than to absolute coordinates, it stays on its wall when other parts of the layout change.

### Dimensions

Room width, room length and room area are computed by code from the wall graph. They are never stored as independent model output and never taken directly from the language model or VLM.

### Geometry Rules

The validator checks the rules from Table 4 of the proposal after generation, after import and after every edit:

- closed room loops,
- shared boundaries with no gaps or overlaps above tolerance,
- explicit junctions,
- openings fully inside one wall and not overlapping,
- minimum room, door and window sizes,
- reachability from the entrance through doors,
- containment inside the stated plot outline.

If a rule fails, the system repairs the issue when it is safe to do so; otherwise the plan or edit is rejected and the user is told which rule blocked it.

### Scope

The first version supports orthogonal layouts with horizontal and vertical walls. Diagonal and curved walls are out of scope, and imported plans are simplified to orthogonal geometry.

## End-to-End Flows

### Text-to-Plan

1. The user describes the home in chat.
2. The LLM returns a structured room program.
3. Code normalises the program, builds the wall graph and validates it.
4. Invalid geometry is repaired or reported.
5. The frontend shows the 2D plan.
6. The scene builder creates the 3D walkthrough.

### Image-to-Plan

1. The user uploads a PNG, JPG or PDF.
2. Code normalises the image (EXIF orientation, resize, contrast).
3. The VLM returns rooms with bounding boxes, labels and counts.
4. Code converts the reading into the shared room program.
5. The wall graph is built, validated and repaired.
6. The user reviews the imported plan.

### Chat Edit

1. The user sends a follow-up command.
2. The edit agent selects a typed tool and arguments.
3. Code applies the tool to a deep copy of the plan.
4. The full geometry validation runs again.
5. If validation fails, the edit is rolled back.
6. If it succeeds, the new version is stored and shown to the user.

### Export and Share

1. The scene builder exports a GLB model.
2. The renderer creates a PNG preview.
3. The user downloads the files or sends them by email.

## Implementation Notes

| Area | Proposal | Final implementation |
| --- | --- | --- |
| Frontend | Next.js | Static HTML/CSS/JavaScript served by FastAPI |
| Backend | FastAPI with background jobs | FastAPI with synchronous/background-compatible endpoints |
| Storage | SQLite | JSON plan files plus `.versions/` snapshots |
| Sharing | Telegram bot | SMTP email with PNG + GLB attachments |
| Text model | API model with open VLM comparison | Local `qwen2.5:3b`, `llama3.2` comparison, optional OpenAI |
| Vision model | Small open VLM | Local `qwen2.5vl:3b` |
| Evaluation | Initial targets | Full Stage D evaluation with held-out datasets, robustness tests, human ratings and cost/latency reporting |
