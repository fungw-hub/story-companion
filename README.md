# Story Companion

A Mac reading guide for Story Shelf, with an offline browser edition. The fictional sample, *The Night Ferry*, follows three notebook writers through one day at Lantern Quay.

[Open the fictional demo](https://fungw-hub.github.io/story-companion/) · [Download Story Companion for Mac](https://github.com/fungw-hub/story-companion/raw/refs/heads/main/Story-Companion-Mac.zip)

On the Mac, open **Story Companion.app** and choose **Latest released day** and **Follow released entries**. The app reads the local StoryDayDesk release ledger and watches it while open. Pick a numbered entry to keep a spoiler cutoff. Readers can search dialogue, jump to a linked reply, and view illustrations once every covered entry is available. **Save offline edition** makes a portable HTML file containing only the selected range.

The demo starts at entry 18. Search for “Which bell” in the dialogue finder. At entry 19, the linked response and a two-entry illustration become available. The slot numbers keep the original gap at entry 12.

**Finder export.** Install the included Build Story Companion.workflow with Automator, open the app once, then select published PDFs from the same day and choose the Finder Quick Action. Only the selected entries and their eligible links and pictures are exported.

Requires macOS 12 or later and Apple Command Line Tools Python 3. The HTML demo works independently in a browser. The Mac build is ad-hoc signed. The app has no network or model dependency. The public files contain only program code and fictional sample material.

**Build on a Mac.** Run `python3 source/package.py` to create the universal app, Quick Action, sample, and ZIP. Run `python3 -m unittest discover -s source -p test_companion.py` for the release-boundary tests. An existing StoryDayDesk source can be selected with the SCENEDESK_DATA environment variable pointing to its private data directory.
