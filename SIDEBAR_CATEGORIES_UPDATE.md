# CLAW UI Update: Sidebar Tool & Skill Categories

## Summary
Updated the CLAW web UI to display tools and skills **grouped by category with collapsible headers** in the right sidebar, replacing the previous flat list display.

## Changes Made

### 1. Backend Changes

#### `claw/tools/base.py`
- Added `category: str = "Other"` field to `Tool` dataclass
- Updated `tool()` decorator to accept `category` parameter

#### Tool Categories Applied (All 37 tools categorized):
- **Files** (4): list_files, read_file, write_file, delete_file
- **Data** (4): profile_csv, query_data, convert_data, make_chart
- **PDF** (3): list_pdf_pages, read_pdf, pdf_tables
- **Execution** (2): run_python, run_shell
- **Forecasting** (1): forecast_series
- **RAG** (4): rag_ingest, rag_search, rag_documents, rag_forget
- **Memory** (3): remember, recall_memory, forget_memory
- **Mail** (1): send_email
- **Database** (2): db_schema, db_query
- **Sessions** (4): list_sessions, session_summary, create_session, delete_session
- **Delegation** (1): delegate
- **Stockroom** (8): stockroom_summary, stockroom_list_orders, stockroom_create_order, stockroom_import_csv, stockroom_import_status, stockroom_start_report, stockroom_report_status, stockroom_recent_events

#### `claw/core/skills.py`
- Added `category: str = "Workflows"` field to `Skill` dataclass
- Updated `_parse()` to extract category from skill metadata or infer from filename
- Category inference map:
  - csv → Analysis
  - pdf → Documents
  - rag → Search
  - report → Reports
  - forecast → Forecasting
  - tool → Core

#### `claw/web/app.py`
- Updated `/api/tools` endpoint to include `category` field
- Updated `/api/skills` endpoint to include `category` field

### 2. Frontend Changes

#### `claw/web/static/index.html`

**CSS Additions:**
```css
.category-header {
  font-size: 11px;
  letter-spacing: .12em;
  text-transform: uppercase;
  color: var(--accent);
  margin: 12px 0 6px;
  font-weight: 600;
  padding: 0 9px;
  cursor: pointer;
  user-select: none;
  display: flex;
  align-items: center;
  gap: 6px;
}
.category-header::before {
  content: "▶";
  display: inline-block;
  transition: .15s;
  width: 12px;
}
.category-header.collapsed::before {
  transform: rotate(-90deg);
}
.category-items {
  display: flex;
  flex-direction: column;
  gap: 4px;
  transition: max-height .15s, opacity .15s;
}
.category-items.collapsed {
  display: none;
}
```

**JavaScript Updates:**
- Rewrote `loadSkills()` to group skills by category
- Rewrote `loadTools()` to group tools by category
- Both functions now:
  1. Group items by category
  2. Create collapsible category headers
  3. Render items under each category
  4. Sort categories alphabetically

**Interaction:**
- Click category header to collapse/expand
- Arrow icon rotates when collapsed
- Smooth transitions for expand/collapse

### 3. Testing

Added two new unit tests in `tests/test_units.py`:
- `test_all_tools_have_categories()`: Verifies all tools have valid category field
- `test_all_skills_have_categories()`: Verifies all skills have valid category field

### 4. Documentation

Updated `README.md`:
- Clarified UI layout description
- Updated screenshot descriptions to mention categorized displays
- Added note about right sidebar showing "Skills library (workflow categories)" and "Tools explorer (all 29 registered tools) displayed as organized lists with badges"

## User Experience

### Before:
```
Tools
├─ list_files
├─ read_file
├─ write_file
├─ profile_csv
├─ query_data
... (flat list of 37 tools)
```

### After:
```
Tools
▶ Data (4)
  ├─ profile_csv
  ├─ query_data
  ├─ convert_data
  └─ make_chart
▶ Files (4)
  ├─ list_files
  ├─ read_file
  ├─ write_file
  └─ delete_file [priv]
▶ PDF (3)
  ├─ list_pdf_pages
  ├─ read_pdf
  └─ pdf_tables
... (12 collapsible categories)
```

Same structure for Skills:
```
Skills
▶ Analysis (1)
  └─ csv-analysis
▶ Core (1)
  └─ tool-discipline [always]
▶ Documents (1)
  └─ pdf-workflow
▶ Forecasting (1)
  └─ forecasting
▶ Reports (1)
  └─ report-writer
▶ Search (1)
  └─ rag-retrieval
```

## Benefits

1. **Better Organization**: Tools/skills grouped by functional area
2. **Improved Discovery**: Users can quickly find tools by category
3. **Reduced Clutter**: Collapsible headers keep sidebar clean
4. **Scalability**: Easy to add new tools without overwhelming UI
5. **Visual Hierarchy**: Clear separation between different tool types

## Implementation Status

✅ All tool files updated with categories (13 files)
✅ Skill dataclass updated with category support
✅ API endpoints return category field
✅ Frontend renders grouped, collapsible categories
✅ CSS styling for category headers
✅ Unit tests added for validation
✅ Code compiles without errors
✅ README documentation updated

## Next Steps

To verify the UI changes:
1. Start CLAW: `docker compose up -d --build`
2. Open web UI: `http://localhost:8787`
3. Check right sidebar → Skills and Tools sections
4. Verify categories display with collapsible headers
5. Test expand/collapse interaction

## Files Modified

- `claw/tools/base.py`
- `claw/tools/files.py`
- `claw/tools/data.py`
- `claw/tools/pdf.py`
- `claw/tools/exec.py`
- `claw/tools/forecast.py`
- `claw/tools/rag.py`
- `claw/tools/memory_tools.py`
- `claw/tools/mailer.py`
- `claw/tools/database.py`
- `claw/tools/sessions.py`
- `claw/tools/subagent.py`
- `claw/tools/stockroom.py`
- `claw/core/skills.py`
- `claw/web/app.py`
- `claw/web/static/index.html`
- `tests/test_units.py`
- `README.md`

**Total: 18 files modified**
