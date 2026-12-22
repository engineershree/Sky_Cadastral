import pg from 'pg';
import dotenv from 'dotenv';

import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

dotenv.config({ path: path.join(__dirname, '.env') });

const { Pool } = pg;

const connectionString = process.env.DATABASE_URL;
const useSsl = Boolean(connectionString && (connectionString.includes('sslmode=require') || connectionString.includes('neon.tech') || connectionString.includes('render.com')));

export const pool = new Pool({
  connectionString,
  ssl: useSsl ? { rejectUnauthorized: false } : false
});

pool.on('error', (err) => {
  console.error('❌ [POSTGRES POOL ERROR] Unexpected idle client error:', err.message);
});

// Ensure edge_dimensions and calculated area columns exist in plots table when connected
if (connectionString) {
  pool.query("ALTER TABLE plots ADD COLUMN IF NOT EXISTS edge_dimensions JSONB DEFAULT '[]'::jsonb").catch((err) => {
    console.warn('⚠️ [DB] Warning adding edge_dimensions column:', err.message);
  });
  pool.query("ALTER TABLE plots ADD COLUMN IF NOT EXISTS calculated_area_sqft NUMERIC(12, 2)").catch((err) => {
    console.warn('⚠️ [DB] Warning adding calculated_area_sqft column:', err.message);
  });
  pool.query("ALTER TABLE plots ADD COLUMN IF NOT EXISTS calculated_area_sqm NUMERIC(12, 2)").catch((err) => {
    console.warn('⚠️ [DB] Warning adding calculated_area_sqm column:', err.message);
  });
}

// In-Memory fallback store for projects, layouts and plots when PostgreSQL connection is unavailable
const memoryStore = {
  projects: new Map(),
  layouts: new Map(),
  plots: new Map()
};

export const query = async (text, params = []) => {
  if (connectionString) {
    // When DATABASE_URL is configured, PostgreSQL is the authoritative production source of truth.
    // Errors must NOT be swallowed or silently converted into fake in-memory success.
    try {
      return await pool.query(text, params);
    } catch (err) {
      console.error(`❌ [POSTGRES ERROR] Query failed: ${err.message}\nSQL: ${text.slice(0, 100)}...`);
      throw err;
    }
  }

  // Isolated development/test fallback only when NO DATABASE_URL is configured
  console.warn('⚠️ [DB FALLBACK] Executing in-memory query (no DATABASE_URL configured)');
  return handleMemoryQuery(text, params);
};

function handleMemoryQuery(text, params) {
  const sql = text.trim();

  // 1. SELECT COUNT(*) FROM ...
  if (sql.startsWith('SELECT COUNT(*) FROM layouts')) {
    return { rows: [{ count: memoryStore.layouts.size }] };
  }
  if (sql.startsWith('SELECT COUNT(*) FROM plots')) {
    return { rows: [{ count: memoryStore.plots.size }] };
  }
  if (sql.startsWith('SELECT COUNT(*) FROM projects')) {
    return { rows: [{ count: memoryStore.projects.size }] };
  }
  if (sql.includes('SELECT NOW()')) {
    return { rows: [{ now: new Date().toISOString(), current_database: 'In-Memory Fallback DB' }] };
  }

  // 1b. INSERT INTO projects
  if (sql.startsWith('INSERT INTO projects')) {
    const project = {
      id: params[0],
      name: params[1],
      owner_name: params[2],
      address: params[3],
      description: params[4],
      created_at: new Date().toISOString()
    };
    memoryStore.projects.set(project.id, project);
    return { rows: [project] };
  }

  // 1c. SELECT ... FROM projects
  if (sql.includes('FROM projects')) {
    return { rows: Array.from(memoryStore.projects.values()) };
  }

  // 1d. DELETE FROM projects
  if (sql.startsWith('DELETE FROM projects')) {
    memoryStore.projects.delete(params[0]);
    return { rows: [] };
  }

  // 2. INSERT INTO layouts
  if (sql.startsWith('INSERT INTO layouts')) {
    let status = 'Published';
    let extracted_plots_count = params[4];
    let infrastructure_geometry = params[5];

    if (params.length >= 7) {
      status = params[4] || 'Needs Verification';
      extracted_plots_count = params[5];
      infrastructure_geometry = params[6];
    }

    const layout = {
      id: params[0],
      project_id: params[1],
      project_name: params[2],
      name: params[3],
      status: status,
      extracted_plots_count: extracted_plots_count,
      infrastructure_geometry: typeof infrastructure_geometry === 'string' ? JSON.parse(infrastructure_geometry) : infrastructure_geometry,
      uploaded_at: new Date().toISOString()
    };
    memoryStore.layouts.set(layout.id, layout);
    return { rows: [layout] };
  }

  // 3. DELETE FROM plots WHERE layout_id = $1
  if (sql.startsWith('DELETE FROM plots WHERE layout_id')) {
    for (const [id, plot] of memoryStore.plots.entries()) {
      if (plot.layout_id === params[0]) {
        memoryStore.plots.delete(id);
      }
    }
    return { rows: [] };
  }

  // 4. INSERT INTO plots
  if (sql.startsWith('INSERT INTO plots')) {
    const safeJson = (v) => {
      if (typeof v !== 'string') return v;
      try { return JSON.parse(v); } catch (_) { return v; }
    };
    const hasCalcCols = sql.includes('calculated_area_sqft');
    const plot = hasCalcCols ? {
      id: params[0],
      plot_number: params[1],
      layout_id: params[2],
      project: params[3],
      area: params[4],
      unit: params[5],
      length: params[6],
      width: params[7],
      document_area: params[8],
      calculated_area_sqft: params[9],
      calculated_area_sqm: params[10],
      facing: params[11],
      facing_road_width: params[12],
      polygon_geometry: safeJson(params[13]),
      edge_dimensions: safeJson(params[14]),
      valuation: params[15],
      price_per_sqft: params[16],
      status: params[17],
      location: params[18],
      verification_status: params[19] || 'Verified',
      valuation_notes: params[20]
    } : {
      id: params[0],
      plot_number: params[1],
      layout_id: params[2],
      project: params[3],
      area: params[4],
      unit: params[5],
      length: params[6],
      width: params[7],
      document_area: params[8],
      facing: params[9],
      facing_road_width: params[10],
      polygon_geometry: safeJson(params[11]),
      edge_dimensions: safeJson(params[12]),
      valuation: params[13],
      price_per_sqft: params[14],
      status: params[15],
      location: params[16],
      verification_status: params[17] || 'Verified',
      valuation_notes: params[18]
    };
    memoryStore.plots.set(plot.id, plot);
    return { rows: [plot] };
  }

  // 5. UPDATE layouts SET status = 'Published'
  if (sql.includes("UPDATE layouts SET status = 'Published'")) {
    const layoutId = params[0];
    const layout = memoryStore.layouts.get(layoutId);
    if (layout) {
      layout.status = 'Published';
      memoryStore.layouts.set(layoutId, layout);
      return { rows: [layout] };
    }
    return { rows: [{ id: layoutId, status: 'Published' }] };
  }

  // 6. SELECT ... FROM plots WHERE layout_id = $1 AND verification_status NOT IN (...)
  if (sql.includes('FROM plots') && sql.includes('NOT IN')) {
    const unverified = [];
    for (const plot of memoryStore.plots.values()) {
      const statusUpper = (plot.verification_status || '').toUpperCase();
      if (plot.layout_id === params[0] && !['VERIFIED', 'PUBLISHED', 'APPROVED'].includes(statusUpper)) {
        unverified.push(plot);
      }
    }
    return { rows: unverified };
  }

  // 6b. UPDATE plots SET verification_status = 'Verified'
  if (sql.includes('UPDATE plots SET verification_status')) {
    const layoutId = params[0];
    for (const plot of memoryStore.plots.values()) {
      if (plot.layout_id === layoutId) {
        plot.verification_status = 'Verified';
      }
    }
    return { rows: [] };
  }

  // 7. SELECT ... FROM plots WHERE layout_id = $1
  if (sql.includes('FROM plots') && sql.includes('WHERE layout_id')) {
    const matched = [];
    for (const plot of memoryStore.plots.values()) {
      if (plot.layout_id === params[0]) {
        matched.push(plot);
      }
    }
    return { rows: matched };
  }

  // 8. SELECT ... FROM layouts WHERE id = $1
  if (sql.includes('FROM layouts') && sql.includes('WHERE l.id = $1')) {
    const layout = memoryStore.layouts.get(params[0]);
    return { rows: layout ? [layout] : [] };
  }
  // 8b. SELECT ... FROM layouts WHERE status = 'Published'
  if (sql.includes('FROM layouts WHERE status') || sql.includes('FROM layouts')) {
    return { rows: Array.from(memoryStore.layouts.values()) };
  }

  // 9. SELECT ... FROM plots
  if (sql.includes('FROM plots')) {
    return { rows: Array.from(memoryStore.plots.values()) };
  }

  return { rows: [] };
}
