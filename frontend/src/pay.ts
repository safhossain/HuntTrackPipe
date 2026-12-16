// "Fill pay fields": the API reads Comp_Min / Comp_Max / Comp_Currency / Comp_Period from the
// Compensation text (backend/compensation.py, the only parser). The values land in the form as
// ordinary edits, so nothing is saved until the user saves. Comp_Source is left to the user.
import { api, type Row, type RowValue } from './api/client'

export async function fillPayFields(row: Row, set: (column: string, value: RowValue) => void): Promise<string[]> {
  const r = await api.parseCompensation(row.Compensation ?? null, row.Location_Country ?? null)
  for (const [column, value] of Object.entries(r.values)) set(column, value)
  return r.notes
}
