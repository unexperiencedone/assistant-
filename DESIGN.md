---
name: Nova
description: Survey Sheet. A plain working app with a map sheet's discipline, where your projects are hills.
colors:
  paper: "#f2f5ee"
  paper-shade: "#e3ebdf"
  sheet: "#fbfdf9"
  pen: "#24382f"
  pen-soft: "#4a5e54"
  faint: "#5d6f66"
  edge: "#6d8a7d"
  guide: "#b7d0c6"
  shell: "#2f4a3e"
  land: "#dfe9d4"
  contour: "#b3805f"
  river: "#9cc4cb"
  spot: "#e6ab8c"
  focus: "#a8573a"
  water-ink: "#2f6577"
  done: "#2f6a4e"
  failed: "#a13d35"
typography:
  headline:
    fontFamily: "Alegreya Sans, Hind, system-ui, sans-serif"
    fontSize: "29px"
    fontWeight: 800
    lineHeight: 1.15
    letterSpacing: "-0.01em"
  title:
    fontFamily: "Alegreya Sans, Hind, system-ui, sans-serif"
    fontSize: "20px"
    fontWeight: 800
    lineHeight: 1.2
  body:
    fontFamily: "Alegreya Sans, Hind, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 500
    lineHeight: 1.45
  label:
    fontFamily: "Alegreya Sans, Hind, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 700
    lineHeight: 1.3
rounded:
  box: "3px"
  switch: "12px"
spacing:
  row: "7px"
  item: "13px"
  page: "28px"
components:
  button:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.pen}"
    rounded: "{rounded.box}"
    padding: "5px 13px 6px"
  button-next:
    backgroundColor: "{colors.spot}"
    textColor: "{colors.pen}"
    rounded: "{rounded.box}"
  menu-item-open:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.pen}"
    rounded: "{rounded.box}"
---

# Design System: Nova

## Overview

**Creative North Star: "The Survey Sheet"**

Nova is a working tool first: a side menu, one main column, one column for what needs you.
What makes it Nova's is borrowed from a printed map sheet: contour lines, road symbols, thin
rules, one humanist sans. It borrows type, colour, density and one drawing, never the layout.

Chosen by the owner on 2026-12-19 from four built mock-ups, then recoloured at the owner's word
to something more soothing. It replaced "Manga x HUD".

## Colors

Sage paper, deep green ink, and one warm clay, which is green's complement.

### Primary
- **Spot clay** (spot): the next action, live state, the count of things waiting. Always a fill under ink; on paper it is only 1.8:1.
- **Focus clay** (focus): outlines, and the edges of the "reads and posts" road.

### Secondary
- **Shell** (shell): the side menu, and a switch that is on.
- **Contour** (contour), **land** (land), **river** (river): the map and Nova's own mark. Contour also edges the clay button.
- **Water ink** (water-ink): what kind of thing an item is, and progress.

### Neutral
- **Paper, paper-shade, sheet**: the page, the right column, and what is written on.
- **Pen, pen-soft, faint**: text, second text (5.7:1), past things (4.9:1).
- **Edge** (edge): frames, 3.4:1. **Guide** (guide): the light rule between rows.

### Named Rules
**The One Clay Rule.** One clay button per item. If two things in a group are clay, neither is next.

**The Line Says It Too.** State is never colour alone: a road is double, dashed or dotted, and a word says the same.

## Typography

Alegreya Sans for everything, Hind for Devanagari, both self-hosted. Weight and size make the
order: 800 for headings and names, 700 for controls and column heads, 500 for reading.
`font-size-adjust: .48` evens its small x-height. IBM Plex Mono remains for machine values on
the older screens. No capitals for labels, and no small label above a heading.

## Layout

Menu 204px, main column, right column 340px. The main column scrolls; the ask bar never leaves.
Below 1180px both side columns narrow, below 940px the right column goes under, below 700px the
menu becomes a strip. Rows are ruled lists and tables, not cards.

## Elevation & Depth

Flat. No shadows. Depth is the shade of the paper and the weight of a 1 to 1.5px line.

## Shapes

3px corners on boxes and controls. Round only for switches, counts, dots and Nova's mark.

## Components

### The map (signature)
Every project touched in the last month is a hill, as high as the time it took this week. Time
is every minute a project was open in front of the owner in any program, joined with coding
sessions, saves and commits; each minute counts once and breaks are left out. Contours are traced from that height field and the river follows its lowest
ground (`canvas/src/spaces/relief.js`); nothing is drawn by hand. The table under it carries
the same numbers and is what the keyboard and a screen reader use.

### Roads
Connections draws each app's route as a map does: double line reads and posts, dashed reads
only, dotted is not signed in. A legend sits above the table.

### Buttons
1.5px edge, 3px corners, land on hover. The next action is clay. Disabled fades its edge.

### Side menu
Every place is one press away; keys 1 to 4 open Now, Work, Studio and You. The foot says what
Nova is doing, from its real status.

### Needs you
Kind in water ink, title, detail, actions. F1 to F3 press the first three.

### Conversation
The last thing said sits above the ask bar. The whole conversation opens in the map's place, by
itself when something new is said.

### Nova's mark
A hill seen from above. Land when idle, clay when busy.

## Do's and Don'ts

### Do:
- **Do** use a ruled table or list before a card.
- **Do** say what a number is measured from.

### Don't:
- **Don't** set clay text on paper.
- **Don't** add texture, paper effects or map ornament elsewhere; the map is the one drawing.
