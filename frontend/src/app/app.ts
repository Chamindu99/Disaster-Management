import { CommonModule } from '@angular/common';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  AgentMessage,
  AllocationRecord,
  DistrictPoolState,
  EventType,
  NegotiationRound,
  PhaseTrace,
  PresetScenario,
  PriorityTier,
  RESOURCE_KEYS,
  RESOURCE_LABELS,
  ResourceKey,
  RunsHistoryResponse,
  SimulateResponse,
  StructuredIncidentInput,
  SystemStateResponse,
} from './models/disaster.models';
import { DisasterApiService } from './services/disaster-api.service';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App implements OnInit {
  private readonly api = inject(DisasterApiService);

  readonly resourceKeys: ResourceKey[] = RESOURCE_KEYS;
  readonly resourceLabels = RESOURCE_LABELS;
  readonly supportedDistricts = [
    'Colombo',
    'Kalutara',
    'Gampaha',
    'Ratnapura',
    'Galle',
    'Kandy',
    'Matara',
  ];
  readonly disasterTypes = [
    { value: 'flash_flood', label: 'Flash Flood' },
    { value: 'flood', label: 'Flood' },
    { value: 'landslide', label: 'Landslide' },
    { value: 'cyclone', label: 'Cyclone' },
    { value: 'tsunami', label: 'Tsunami' },
    { value: 'coastal_erosion', label: 'Coastal Erosion' },
    { value: 'drought', label: 'Drought' },
  ];
  readonly eventFilters: Array<'ALL' | EventType> = [
    'ALL',
    'ALERT_RECEIVED',
    'RISK_ASSESSED',
    'ALLOCATION_PROPOSED',
    'NEGOTIATION_REQUEST',
    'ALLOCATION_FINALIZED',
    'FALLBACK_USED',
  ];

  readonly state = signal<SystemStateResponse | null>(null);
  readonly lastRun = signal<SimulateResponse | null>(null);
  readonly runsHistory = signal<RunsHistoryResponse['runs']>([]);
  readonly loading = signal<boolean>(false);
  readonly simulating = signal<boolean>(false);
  readonly errorMessage = signal<string | null>(null);
  readonly statusBanner = signal<string | null>(null);

  // Simulator controls
  readonly inputMode = signal<'raw' | 'structured'>('raw');
  readonly useLlm = signal<boolean>(true);
  readonly scenarioName = signal<string>('Kalutara Dual High-Risk Crisis');
  readonly rawAlertText = signal<string>(
    'URGENT: Landslide in Bulathsinhala, Kalutara isolating 340 displaced residents, 5 hours delay, 18 injured.\n' +
      'හදිසි අනතුරු ඇඟවීම: කළුතර Kalutara North Kalu Ganga flash flood affecting 480 displaced residents, 3.5 hours delay, 6 injured, trapped on rooftops.'
  );
  readonly structuredDrafts = signal<StructuredIncidentInput[]>([
    {
      location: 'Bulathsinhala Landslide Zone',
      district: 'Kalutara',
      disaster_type: 'landslide',
      displaced_count: 340,
      delay_hours: 5.0,
      injured_count: 18,
      trapped_or_isolated: true,
      description: 'Slope failure isolating Bulathsinhala residents.',
      language: 'en',
    },
    {
      location: 'Kalutara North (Kalu Ganga)',
      district: 'Kalutara',
      disaster_type: 'flash_flood',
      displaced_count: 480,
      delay_hours: 3.5,
      injured_count: 6,
      trapped_or_isolated: true,
      description: 'Kalu Ganga river overflow stranding residents on rooftops.',
      language: 'en',
    },
  ]);

  // Log tab & filter controls
  readonly activeLogTab = signal<'negotiations' | 'message_bus' | 'runs_history'>('negotiations');
  readonly selectedEventFilter = signal<'ALL' | EventType>('ALL');
  readonly selectedPhaseIndex = signal<number>(1);

  // Computed derived views
  readonly districtList = computed<DistrictPoolState[]>(() => {
    const s = this.state();
    if (!s) return [];
    return this.supportedDistricts
      .map((d) => s.districts[d])
      .filter((item): item is DistrictPoolState => Boolean(item));
  });

  readonly filteredMessages = computed<AgentMessage[]>(() => {
    const messages = this.state()?.message_bus ?? [];
    const filter = this.selectedEventFilter();
    if (filter === 'ALL') return messages;
    return messages.filter((m) => m.event_type === filter);
  });

  readonly kpiSummary = computed(() => {
    const s = this.state();
    if (!s || s.allocations.length === 0) {
      return {
        incidents: 0,
        avgFulfillment: 100,
        transfersAccepted: 0,
        totalDeficitUnits: 0,
        busEvents: s?.message_bus.length ?? 0,
      };
    }
    const totalReq = s.allocations.reduce(
      (sum, a) => sum + this.bundleTotal(a.requested),
      0
    );
    const totalAlloc = s.allocations.reduce(
      (sum, a) => sum + this.bundleTotal(a.allocated_total),
      0
    );
    const totalDeficit = s.allocations.reduce(
      (sum, a) => sum + this.bundleTotal(a.final_deficit),
      0
    );
    const transfersAccepted = s.negotiations.filter((r) => r.accepted_qty > 0).length;
    return {
      incidents: s.incidents.length,
      avgFulfillment: totalReq > 0 ? Math.round((totalAlloc / totalReq) * 1000) / 10 : 100,
      transfersAccepted,
      totalDeficitUnits: totalDeficit,
      busEvents: s.message_bus.length,
    };
  });

  readonly activePhase = computed<PhaseTrace | null>(() => {
    const phases = this.lastRun()?.phases ?? [];
    if (phases.length === 0) return null;
    const idx = Math.min(this.selectedPhaseIndex(), phases.length - 1);
    return phases[idx] ?? null;
  });

  ngOnInit(): void {
    this.refreshState();
    this.loadRunsHistory();
  }

  refreshState(): void {
    this.loading.set(true);
    this.errorMessage.set(null);
    this.api.getState().subscribe({
      next: (data) => {
        this.state.set(data);
        this.loading.set(false);
      },
      error: (err) => {
        this.loading.set(false);
        this.errorMessage.set(
          `Cannot reach FastAPI backend (${err?.status || 'offline'}: ${err?.statusText || 'network error'}). Make sure Uvicorn is running on http://127.0.0.1:8000.`
        );
      },
    });
  }

  loadRunsHistory(): void {
    this.api.getRuns().subscribe({
      next: (res) => this.runsHistory.set([...res.runs].reverse()),
      error: () => {
        // Non-blocking
      },
    });
  }

  applyPreset(preset: PresetScenario, runImmediately = false): void {
    this.scenarioName.set(preset.title);
    if (preset.incidents && preset.incidents.length > 0) {
      this.inputMode.set('structured');
      this.structuredDrafts.set(preset.incidents.map((item) => ({ ...item })));
    } else if (preset.raw_alert) {
      this.inputMode.set('raw');
      this.rawAlertText.set(preset.raw_alert);
    }

    if (runImmediately) {
      this.runSimulation();
    } else {
      this.statusBanner.set(`Loaded preset "${preset.title}" into simulator editor.`);
    }
  }

  addStructuredIncident(): void {
    this.structuredDrafts.update((list) => [
      ...list,
      {
        location: 'New Incident Sector',
        district: 'Kalutara',
        disaster_type: 'flood',
        displaced_count: 220,
        delay_hours: 3.0,
        injured_count: 4,
        trapped_or_isolated: false,
        description: 'Field alert requiring emergency coordination.',
        language: 'en',
      },
    ]);
  }

  removeStructuredIncident(index: number): void {
    this.structuredDrafts.update((list) => list.filter((_, idx) => idx !== index));
  }

  runSimulation(): void {
    this.simulating.set(true);
    this.errorMessage.set(null);
    this.statusBanner.set(null);

    const payload =
      this.inputMode() === 'raw'
        ? {
            raw_alert: this.rawAlertText().trim(),
            use_llm: this.useLlm(),
            scenario_name: this.scenarioName().trim() || 'Custom Raw Alert',
          }
        : {
            incidents: this.structuredDrafts(),
            use_llm: this.useLlm(),
            scenario_name: this.scenarioName().trim() || 'Structured Multi-Incident Run',
          };

    this.api.simulate(payload).subscribe({
      next: (res) => {
        this.lastRun.set(res);
        this.state.set(res.state);
        this.selectedPhaseIndex.set(1);
        this.simulating.set(false);
        this.statusBanner.set(
          `Completed ${res.run_id} (${res.mode === 'llm_gemini' ? 'Gemini LLM' : 'Rule-Based Fallback'}) — ` +
            `${res.state.incidents.length} total incident(s) coordinated.`
        );
        this.loadRunsHistory();
      },
      error: (err) => {
        this.simulating.set(false);
        this.errorMessage.set(
          err?.error?.detail || 'Simulation failed. Check input fields and FastAPI backend.'
        );
      },
    });
  }

  resetSystem(): void {
    this.loading.set(true);
    this.errorMessage.set(null);
    this.api.reset(false).subscribe({
      next: (freshState) => {
        this.state.set(freshState);
        this.lastRun.set(null);
        this.loading.set(false);
        this.statusBanner.set(
          'All 6 district pools & DMC Central Reserve restored to initial capacities; active logs cleared.'
        );
      },
      error: () => {
        this.loading.set(false);
        this.errorMessage.set('Failed to reset system state.');
      },
    });
  }

  exportJson(): void {
    const s = this.state();
    if (!s) return;
    this.api.exportStateAsJson(s, this.lastRun());
  }

  exportCsv(): void {
    const s = this.state();
    if (!s) return;
    this.api.exportSummaryAsCsv(s);
  }

  remainingPct(remaining: number, initial: number): number {
    if (initial <= 0) return 0;
    return Math.max(0, Math.min(100, Math.round((remaining / initial) * 100)));
  }

  barColor(remaining: number, initial: number): string {
    const pct = this.remainingPct(remaining, initial);
    if (pct === 0) return 'bg-rose-600';
    if (pct <= 30) return 'bg-amber-500';
    if (pct <= 65) return 'bg-sky-600';
    return 'bg-emerald-600';
  }

  priorityBadgeClass(tier: PriorityTier): string {
    switch (tier) {
      case 'CRITICAL':
        return 'bg-rose-100 text-rose-800 border-rose-300';
      case 'HIGH':
        return 'bg-amber-100 text-amber-800 border-amber-300';
      case 'MEDIUM':
        return 'bg-sky-100 text-sky-800 border-sky-300';
      default:
        return 'bg-slate-100 text-slate-700 border-slate-300';
    }
  }

  eventBadgeClass(eventType: EventType): string {
    switch (eventType) {
      case 'ALERT_RECEIVED':
        return 'bg-slate-100 text-slate-800 border-slate-300';
      case 'RISK_ASSESSED':
        return 'bg-indigo-100 text-indigo-800 border-indigo-300';
      case 'ALLOCATION_PROPOSED':
        return 'bg-sky-100 text-sky-800 border-sky-300';
      case 'NEGOTIATION_REQUEST':
        return 'bg-amber-100 text-amber-800 border-amber-300';
      case 'ALLOCATION_FINALIZED':
        return 'bg-emerald-100 text-emerald-800 border-emerald-300';
      case 'FALLBACK_USED':
        return 'bg-purple-100 text-purple-800 border-purple-300';
    }
  }

  negotiationStatusClass(status: NegotiationRound['status']): string {
    switch (status) {
      case 'GRANTED':
        return 'bg-emerald-100 text-emerald-800 border-emerald-300';
      case 'PARTIAL':
        return 'bg-sky-100 text-sky-800 border-sky-300';
      case 'DECLINED_RESERVE_PROTECTED':
        return 'bg-amber-100 text-amber-800 border-amber-300';
      case 'DECLINED_NO_STOCK':
        return 'bg-rose-100 text-rose-800 border-rose-300';
    }
  }

  bundleTotal(bundle: Record<ResourceKey, number>): number {
    return this.resourceKeys.reduce((acc, k) => acc + (bundle[k] || 0), 0);
  }

  getReasoningForIncident(incidentId: string): string {
    const inc = this.state()?.incidents.find((i) => i.incident_id === incidentId);
    return inc?.reasoning_notes ?? '';
  }

  getTriageModeForIncident(incidentId: string): string {
    const inc = this.state()?.incidents.find((i) => i.incident_id === incidentId);
    return inc?.triage_mode ?? 'rule_fallback';
  }

  formatTime(iso: string): string {
    try {
      return new Date(iso).toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      });
    } catch {
      return iso;
    }
  }

  formatJson(obj: unknown): string {
    return JSON.stringify(obj, null, 2);
  }

  hasDeficit(alloc: AllocationRecord): boolean {
    return this.bundleTotal(alloc.final_deficit) > 0;
  }
}
