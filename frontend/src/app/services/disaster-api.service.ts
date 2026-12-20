import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import {
  RESOURCE_KEYS,
  RunsHistoryResponse,
  SimulateRequest,
  SimulateResponse,
  SystemStateResponse,
} from '../models/disaster.models';

@Injectable({
  providedIn: 'root',
})
export class DisasterApiService {
  private readonly http = inject(HttpClient);
  private readonly apiBase =
    typeof window !== 'undefined' &&
    (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1') &&
    window.location.port !== '8000'
      ? 'http://127.0.0.1:8000/api'
      : '/api';

  getState(): Observable<SystemStateResponse> {
    return this.http.get<SystemStateResponse>(`${this.apiBase}/state`);
  }

  simulate(payload: SimulateRequest): Observable<SimulateResponse> {
    return this.http.post<SimulateResponse>(`${this.apiBase}/incidents/simulate`, payload);
  }

  reset(clearHistory = false): Observable<SystemStateResponse> {
    return this.http.post<SystemStateResponse>(
      `${this.apiBase}/reset?clear_history=${clearHistory ? 'true' : 'false'}`,
      {}
    );
  }

  getRuns(): Observable<RunsHistoryResponse> {
    return this.http.get<RunsHistoryResponse>(`${this.apiBase}/runs`);
  }

  exportStateAsJson(state: SystemStateResponse, lastRun: SimulateResponse | null): void {
    const report = {
      exported_at: new Date().toISOString(),
      project: 'OUSL EEI6320/EES6320 Project 2 - Intelligent Disaster Response & Emergency Coordination System',
      mode: state.mode,
      fallback_reason: state.fallback_reason,
      last_run_id: state.last_run_id,
      last_scenario_name: state.last_scenario_name,
      phases: lastRun?.phases ?? [],
      districts: state.districts,
      central_reserve: state.central_reserve,
      incidents: state.incidents,
      allocations: state.allocations,
      negotiations: state.negotiations,
      message_bus: state.message_bus,
    };
    const blob = new Blob([JSON.stringify(report, null, 2)], {
      type: 'application/json;charset=utf-8',
    });
    this.triggerDownload(blob, `dmc_simulation_report_${this.timestampSlug()}.json`);
  }

  exportSummaryAsCsv(state: SystemStateResponse): void {
    const headers = [
      'Rank',
      'District_Rank',
      'Incident_ID',
      'District',
      'Location',
      'Disaster_Type',
      'Risk_Score',
      'Priority_Tier',
      'Fulfillment_Pct',
      ...RESOURCE_KEYS.flatMap((r) => [
        `Req_${r}`,
        `Local_${r}`,
        `Neg_${r}`,
        `Deficit_${r}`,
      ]),
      'Negotiation_Sources',
    ];

    const rows = state.allocations.map((alloc) => [
      alloc.priority_rank,
      alloc.district_rank,
      alloc.incident_id,
      alloc.district,
      alloc.location,
      alloc.disaster_type,
      alloc.risk_score,
      alloc.priority_tier,
      alloc.fulfillment_pct,
      ...RESOURCE_KEYS.flatMap((r) => [
        alloc.requested[r],
        alloc.allocated_local[r],
        alloc.allocated_negotiated[r],
        alloc.final_deficit[r],
      ]),
      alloc.negotiation_sources.join(' | '),
    ]);

    const escapeCell = (val: unknown): string => {
      const str = String(val ?? '');
      return /[",\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
    };

    const csvLines = [
      headers.map(escapeCell).join(','),
      ...rows.map((row) => row.map(escapeCell).join(',')),
    ];

    // Append district pool balances section for the 5-page report appendix
    csvLines.push('');
    csvLines.push('DISTRICT_RESOURCE_POOLS_SUMMARY');
    csvLines.push(
      [
        'District',
        'Province',
        ...RESOURCE_KEYS.flatMap((r) => [
          `Initial_${r}`,
          `Remaining_${r}`,
          `LocalUsed_${r}`,
          `LentOut_${r}`,
          `BorrowedIn_${r}`,
        ]),
      ].join(',')
    );
    for (const pool of Object.values(state.districts)) {
      csvLines.push(
        [
          pool.district,
          pool.province,
          ...RESOURCE_KEYS.flatMap((r) => [
            pool.initial[r],
            pool.remaining[r],
            pool.allocated_local[r],
            pool.lent_out[r],
            pool.borrowed_in[r],
          ]),
        ]
          .map(escapeCell)
          .join(',')
      );
    }

    const blob = new Blob([csvLines.join('\r\n')], {
      type: 'text/csv;charset=utf-8',
    });
    this.triggerDownload(blob, `dmc_allocation_appendix_${this.timestampSlug()}.csv`);
  }

  private timestampSlug(): string {
    return new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  }

  private triggerDownload(blob: Blob, filename: string): void {
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
    URL.revokeObjectURL(url);
  }
}
