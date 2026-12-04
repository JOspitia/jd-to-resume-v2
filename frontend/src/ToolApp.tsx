import { useCallback, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { ArrowLeft, Briefcase, FileText, RotateCcw } from 'lucide-react';

import { useProfile } from './hooks/useProfile';
import { useAudit } from './hooks/useAudit';
import { useGeneration } from './hooks/useGeneration';
import { useYamlEditor } from './hooks/useYamlEditor';
import { useRedesign } from './hooks/useRedesign';
import { useCoverLetter } from './hooks/useCoverLetter';
import { useJobSearch } from './hooks/useJobSearch';
import type { Generation } from './hooks/useGeneration';
import type { YamlEditorOps } from './hooks/useYamlEditor';
import { apiUrl } from './lib/api';
import { buildGenerationJobDescription } from './lib/jobsApi';
import { downloadPdfOrOpen } from './lib/pdf';
import type { JobPosting, VacancyGenerationContext } from './types/jobs';
import { buildMatchContext } from './types/jobs';

import { Section } from './components/Section';
import { DeliverableSwitch } from './components/DeliverableSwitch';
import { ProfileSelector } from './components/ProfileSelector';
import { CvUploader } from './components/CvUploader';
import { JobContext } from './components/JobContext';
import { AdvancedOptions } from './components/AdvancedOptions';
import { CoverLetterOptions } from './components/CoverLetterOptions';
import { ActionBar } from './components/ActionBar';
import { GenerationProgress } from './components/GenerationProgress';
import { ResultsPanel } from './components/ResultsPanel';
import { RedesignPanel } from './components/RedesignPanel';
import { YamlEditorPanel } from './components/YamlEditorPanel';
import { AuditPanel } from './components/AuditPanel';
import { CoverLetterPanel } from './components/CoverLetterPanel';
import { PdfPreviewModal } from './components/PdfPreviewModal';
import { PhotoField } from './components/PhotoField';
import { VacantesTab } from './components/VacantesTab';
import { Button } from './components/ui/Button';
import { ThemeToggle } from './components/ThemeToggle';

/**
 * The two sections of the tool (spec S7: a new tab in ToolApp).
 */
type ToolTab = 'cv' | 'vacantes';

/**
 * ToolApp — T2 of the UX refactor (specs S1-S12).
 *
 * Thin orchestrator: it wires the four hooks together and composes the
 * layout. Each step in the main flow is a `<Section number={n} title="…">`
 * with a numbered tag and a semantic <h2>. The ActionBar is the only
 * sticky element (spec S7) and the only thing it carries is the primary
 * "Generar CV" CTA — every secondary action (preview, audit, translate,
 * reset) lives in the ResultsPanel where it is contextually relevant.
 *
 * Layout order:
 *   0. TABS             — "Generar CV" (this flow) | "Vacantes" (search)
 *   1. PERFIL            — ProfileSelector
 *   2. TU CV             — CvUploader
 *   3. LA VACANTE        — JobContext
 *   4. OPCIONES          — AdvancedOptions (collapsible, default open on
 *                          first visit)
 *   - ActionBar (sticky bottom, full width, just Generate)
 *   - GenerationProgress (only while status === 'generating' || 'error')
 *   - ResultsPanel       (only when status === 'success')
 *   - YamlEditorPanel    (only when yamlReady)
 *   - AuditPanel         (only when atsData is set)
 *
 * Mobile-first: every section is full width on small screens and the
 * ActionBar spans the viewport. The page bottom padding (pb-44) ensures
 * the sticky bar never covers the last interactive element.
 */
export default function ToolApp({ onBack }: { onBack: () => void }) {
  const profile = useProfile();

  // Late-bound bridges (see spec S6 of yaml-editor-ux-refactor.md for the
  // construction-cycle story). Both `useGeneration` and `useYamlEditor` need
  // to reach back into the other hook's API, but the hooks can't depend on
  // each other at definition time. We resolve that here.
  const generationRef = useRef<Generation | null>(null);
  const yamlOpsRef = useRef<YamlEditorOps | null>(null);

  const handleMissingFile = useCallback(() => {
    const generation = generationRef.current;
    if (!generation) return;
    generation.setErrorMessage('Por favor selecciona un archivo PDF de currículum.');
    generation.setStatus('error');
  }, []);

  /**
   * The two sections of the tool (spec S7).
   *
   * The "Vacantes" tab is the vacancy search; it lives next to the
   * generation flow, not inside it. The state of the search lives here
   * (and not inside the tab component) so switching to the generation
   * tab and coming back does not lose the uploaded CV.
   */
  const [tab, setTab] = useState<ToolTab>('cv');
  const jobs = useJobSearch();

  /**
   * The vacancy the generation came from.
   *
   * It holds the deep match (AI, against the original CV) and the
   * pre-score (deterministic, keyword overlap). The audit panel shows
   * them next to the ATS of the generated CV — three numbers, three
   * different measures — and the match gaps travel to the backend so
   * the auditor can check whether the generated CV closed them.
   */
  const [vacancyContext, setVacancyContext] = useState<VacancyGenerationContext | null>(
    null,
  );
  /** What the backend receives as `match_context` (null without a match). */
  const matchContext = buildMatchContext(vacancyContext);

  const audit = useAudit(profile, handleMissingFile, matchContext);
  const generation = useGeneration({ profile, audit, yamlOpsRef, matchContext });
  generationRef.current = generation;
  const yamlEditor = useYamlEditor({ profile, generation, audit });
  yamlOpsRef.current = yamlEditor.ops;
  // "Change the design, keep the text" — re-renders the current YAML without
  // calling the LLM.
  const redesign = useRedesign({ profile, generation });
  // Cover letter deliverable — same inputs, different prompt + response.
  const coverLetter = useCoverLetter({ profile });

  const isCoverLetter = profile.deliverable === 'cover_letter';

  /**
   * "Recrear CV por oferta" (spec S11).
   *
   * The chosen posting travels to the generation flow as the very same
   * `jd` and `target_role` the user would have typed by hand: the
   * `/api/generate` contract does not change at all, only what fills it.
   *
   * Two things travel with it:
   *   * the CV the user already uploaded in this tab — the generator
   *     must not ask for it a second time (the user asked for exactly
   *     that), and
   *   * the match of the vacancy, so the audit can cross the gaps of
   *     the match against the generated CV.
   */
  const handleRecreateCv = useCallback(
    (posting: JobPosting, notes: string) => {
      profile.setJd(buildGenerationJobDescription(posting));
      profile.setTargetRole(posting.title);
      // The notes the user wrote for this vacancy travel as the extra
      // instructions of the generator: they are facts the user provided,
      // and the field is visible in "Opciones avanzadas" so the user can
      // review or edit them before generating.
      profile.setCustomPrompt(notes.trim());
      // The vacancy pane has to be the visible one: the "Requerimientos"
      // mode would hide the description we just filled.
      profile.setStep2Mode('jd');
      // The CV the user already uploaded in this tab: when the
      // generator has none, it takes this one instead of asking again.
      // When the generator already has a file, that one stays: it was
      // the user's explicit choice in the other tab.
      if (!profile.file && jobs.cvFile) {
        profile.setFile(jobs.cvFile);
      }
      // The vacancy the generation comes from: its match (AI) and its
      // pre-score (deterministic) travel with the flow so the audit
      // panel can show the three numbers and the auditor can cross the
      // gaps of the match against the generated CV.
      const prescore =
        posting.prescore?.score ??
        jobs.postings.find((item) => item.id === posting.id)?.prescore?.score ??
        null;
      const match =
        jobs.match && jobs.match.job_id === posting.id ? jobs.match : null;
      setVacancyContext({
        job_id: posting.id,
        job_title: posting.title,
        match,
        prescore,
      });
      setTab('cv');
      window.scrollTo({ top: 0, behavior: 'smooth' });
    },
    [profile, jobs],
  );

  /**
   * The PDF preview modal.
   *
   * The preview used to be a link that navigated to the PDF. In the
   * embedded browser that replaces the whole tab, so the user came back
   * to a reloaded app — landing page, empty form, result lost. The modal
   * shows the PDF over the app instead, so the form stays right there
   * for the next iteration.
   */
  const [pdfPreview, setPdfPreview] = useState<{
    url: string;
    filename: string;
    title: string;
  } | null>(null);

  const openPdfPreview = useCallback(
    (url: string, filename: string, title: string) => {
      if (!url) return;
      setPdfPreview({ url, filename, title });
    },
    [],
  );

  const closePdfPreview = useCallback(() => setPdfPreview(null), []);

  /** Saves the PDF without leaving the app (falls back to a new tab). */
  const downloadPdfFile = useCallback(async (url: string, filename: string) => {
    if (!url) return;
    await downloadPdfOrOpen(url, filename);
  }, []);

  /**
   * Switching the deliverable clears the OTHER deliverable's result, so a
   * stale CV PDF never sits under a letter (or vice versa).
   */
  const handleDeliverableChange = useCallback(
    (value: 'cv' | 'cover_letter') => {
      profile.setDeliverable(value);
      if (value === 'cover_letter') {
        generation.resetGeneration();
      } else {
        coverLetter.reset();
      }
    },
    [profile, generation, coverLetter],
  );

  /**
   * Resets the frontend state across every hook, then purges the backend
   * cache. Lives here because it is the one handler that touches several
   * hooks at once.
   */
  const handleResetProcess = useCallback(async () => {
    profile.resetProfile();
    generation.resetGeneration();
    audit.resetAudit();
    yamlEditor.resetYamlEditor();
    redesign.closePanel();
    coverLetter.reset();
    // The vacancy search is a flow of its own: it is cleared too.
    jobs.reset();
    // And so is the vacancy the generation came from.
    setVacancyContext(null);
    try {
      await fetch(apiUrl('/api/clear-cache'), { method: 'POST' });
    } catch (e) {
      console.error('No se pudo limpiar la caché del backend:', e);
    }
  }, [profile, generation, audit, yamlEditor, redesign, coverLetter, jobs]);

  return (
    <div className="min-h-screen text-foreground flex flex-col items-center pt-10 pb-44 px-4 md:px-8 selection:bg-primary selection:text-primary-foreground relative">
      {/* Top bar — back + reset, compact */}
      <div className="absolute top-4 left-4 flex items-center gap-2 z-20">
        <Button
          onClick={onBack}
          variant="outline"
          size="sm"
          aria-label="Volver a la landing page"
        >
          <ArrowLeft className="w-4 h-4" /> Volver
        </Button>
        <Button
          onClick={handleResetProcess}
          variant="destructive"
          size="sm"
          className="text-xs font-bold"
          aria-label="Reiniciar el proceso completo"
          title="Limpiar campos y borrar la caché de CVs para iniciar de nuevo"
        >
          <RotateCcw className="w-3.5 h-3.5" /> Nuevo
        </Button>
      </div>

      {/* Theme toggle — top right corner of ToolApp */}
      <div className="absolute top-4 right-4 flex items-center gap-2 z-20">
        <ThemeToggle />
      </div>

      {/* Compact header (was a 7xl hero, now 2xl-3xl) — spec S1 */}
      <motion.header
        initial={{ opacity: 0, y: -8 }}
        animate={{ opacity: 1, y: 0 }}
        className="text-center w-full max-w-5xl mt-4 mb-8 z-10"
      >
        <h1 className="text-2xl md:text-3xl font-extrabold font-serif tracking-tight text-foreground">
          Perfect Your Resume.{' '}
          <span className="text-blue-700 underline decoration-4 underline-offset-4 decoration-orange-500">
            Beat the ATS.
          </span>
        </h1>
        <p className="text-sm md:text-base text-muted-foreground mt-2">
          {tab === 'vacantes'
            ? 'Buscá vacantes recientes, compáralas con tu CV y recreá tu CV para la que te interesa.'
            : isCoverLetter
              ? 'Subí tu CV, elegí el perfil, pegá la vacante — redactamos una carta de presentación lista para copiar o para descargar en PDF.'
              : 'Subí tu CV, elegí el perfil, pegá la vacante — generamos un PDF adaptado en minutos.'}
        </p>
      </motion.header>

      {/* Tabs — the generation flow and the vacancy search (spec S7) */}
      <div className="w-full max-w-5xl z-10 mb-6">
        <div
          className="flex gap-1 bg-muted p-0.5 border-2 border-border w-full sm:w-auto"
          role="tablist"
          aria-label="Secciones de la herramienta"
        >
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'cv'}
            onClick={() => setTab('cv')}
            className={`flex-1 sm:flex-none inline-flex items-center justify-center gap-2 px-4 py-2 text-sm font-bold transition-all ${
              tab === 'cv'
                ? 'bg-foreground text-background'
                : 'text-muted-foreground hover:bg-muted'
            }`}
          >
            <FileText className="w-4 h-4" aria-hidden="true" />
            Generar CV
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'vacantes'}
            onClick={() => setTab('vacantes')}
            className={`flex-1 sm:flex-none inline-flex items-center justify-center gap-2 px-4 py-2 text-sm font-bold transition-all ${
              tab === 'vacantes'
                ? 'bg-foreground text-background'
                : 'text-muted-foreground hover:bg-muted'
            }`}
          >
            <Briefcase className="w-4 h-4" aria-hidden="true" />
            Vacantes
          </button>
        </div>
      </div>

      {/* Main flow — numbered sections */}
      <div className="w-full max-w-5xl space-y-6 z-10">
        {tab === 'vacantes' ? (
          <VacantesTab
            jobs={jobs}
            onRecreateCv={handleRecreateCv}
            generatorCvName={profile.file?.name ?? null}
          />
        ) : (
          <>
        {/* Deliverable switch — not a numbered step: it decides what the
            rest of the flow produces, so it sits above the steps. */}
        <DeliverableSwitch
          value={profile.deliverable}
          onChange={handleDeliverableChange}
        />

        <Section number={1} title="PERFIL">
          <ProfileSelector
            domainGame={profile.domainGame}
            onChange={profile.setDomainGame}
          />
        </Section>

        <Section number={2} title="TU CV">
          <CvUploader
            file={profile.file}
            fileInputRef={profile.fileInputRef}
            onFileChange={profile.handleFileChange}
            extractLinkedinInfo={profile.extractLinkedinInfo}
            onExtractLinkedinChange={profile.setExtractLinkedinInfo}
          />
        </Section>

        <Section number={3} title="LA VACANTE">
          <JobContext
            jd={profile.jd}
            onJdChange={profile.setJd}
            step2Mode={profile.step2Mode}
            onStep2ModeChange={profile.setStep2Mode}
            targetRole={profile.targetRole}
            onTargetRoleChange={profile.setTargetRole}
            linkedinUrl={profile.linkedinUrl}
            onLinkedinUrlChange={profile.setLinkedinUrl}
            githubUrl={profile.githubUrl}
            onGithubUrlChange={profile.setGithubUrl}
            portfolioUrl={profile.portfolioUrl}
            onPortfolioUrlChange={profile.setPortfolioUrl}
            translateOnly={profile.translateOnly}
          />

          {/* The photo only exists for the rendered CV. */}
          {!isCoverLetter && (
            <PhotoField
              preview={profile.photoPreview}
              error={profile.photoError}
              inputRef={profile.photoInputRef}
              onChange={profile.handlePhotoChange}
              onClear={profile.clearPhoto}
            />
          )}
        </Section>

        {isCoverLetter ? (
          <Section number={4} title="OPCIONES DE LA CARTA">
            <CoverLetterOptions
              companyName={profile.companyName}
              onCompanyNameChange={profile.setCompanyName}
              tone={profile.coverLetterTone}
              onToneChange={profile.setCoverLetterTone}
              length={profile.coverLetterLength}
              onLengthChange={profile.setCoverLetterLength}
              language={profile.coverLetterLanguage}
              onLanguageChange={profile.setCoverLetterLanguage}
              letterStyle={profile.letterStyle}
              onLetterStyleChange={profile.setLetterStyle}
              letterAccent={profile.letterAccent}
              onLetterAccentChange={profile.setLetterAccent}
              linkedinUrl={profile.linkedinUrl}
            />
          </Section>
        ) : (
          <Section number={4} title="OPCIONES AVANZADAS">
            <AdvancedOptions
              selectedTheme={profile.selectedTheme}
              onThemeChange={profile.setSelectedTheme}
              accentColor={profile.accentColor}
              onAccentColorChange={profile.setAccentColor}
              fitSinglePage={profile.fitSinglePage}
              onFitSinglePageChange={profile.setFitSinglePage}
              pageBreakSection={profile.pageBreakSection}
              onPageBreakSectionChange={profile.setPageBreakSection}
              autoValidateATS={profile.autoValidateATS}
              onAutoValidateAtsChange={profile.setAutoValidateATS}
              editBeforeGenerate={profile.editBeforeGenerate}
              onEditBeforeGenerateChange={profile.setEditBeforeGenerate}
              strictEditsOnly={profile.strictEditsOnly}
              onStrictEditsOnlyChange={profile.setStrictEditsOnly}
              translateOnly={profile.translateOnly}
              onTranslateOnlyChange={profile.setTranslateOnly}
              customPrompt={profile.customPrompt}
              onCustomPromptChange={profile.setCustomPrompt}
            />
          </Section>
        )}

        {isCoverLetter ? (
          <>
            {/* Letter progress (single LLM round-trip, no step stream) */}
            <GenerationProgress
              status={coverLetter.status}
              progress={0}
              stepMessage="Redactando la carta de presentación…"
              elapsedSeconds={coverLetter.elapsedSeconds}
              errorMessage={coverLetter.errorMessage}
              indeterminate
            />

            <CoverLetterPanel
              status={coverLetter.status}
              letter={coverLetter.letter}
              copied={coverLetter.copied}
              onCopy={coverLetter.handleCopy}
              onDownload={coverLetter.handleDownload}
              onRegenerate={coverLetter.handleGenerate}
              onPreviewPdf={() =>
                openPdfPreview(
                  apiUrl(coverLetter.letter?.pdf_url ?? ''),
                  'Carta_de_presentacion.pdf',
                  'Carta de presentación',
                )
              }
              onDownloadPdf={() =>
                void downloadPdfFile(
                  apiUrl(coverLetter.letter?.pdf_url ?? ''),
                  'Carta_de_presentacion.pdf',
                )
              }
            />
          </>
        ) : (
          <>
            {/* Generation progress (only while running) */}
            <GenerationProgress
              status={generation.status}
              progress={generation.progress}
              stepMessage={generation.stepMessage}
              elapsedSeconds={generation.elapsedSeconds}
              errorMessage={generation.errorMessage}
            />

            {/* Results panel (only on success) */}
            <ResultsPanel
              status={generation.status}
              hasYamlSnapshot={!!generation.lastGeneratedYaml}
              atsStatus={audit.atsStatus}
              lastOutputLanguage={generation.lastOutputLanguage}
              auditScores={generation.auditScores}
              translationMeta={generation.translationMeta}
              scoreHistory={audit.scoreHistory}
              pdfDisplayName={generation.displayName}
              onReopenYamlEditor={yamlEditor.handleReopenYamlEditor}
              onOpenRedesign={redesign.openPanel}
              redesignPanel={
                redesign.open ? (
                  <RedesignPanel
                    theme={redesign.theme}
                    accent={redesign.accent}
                    onThemeChange={redesign.setTheme}
                    onAccentChange={redesign.setAccent}
                    onApply={redesign.apply}
                    onCancel={redesign.closePanel}
                    applying={redesign.status === 'applying'}
                    errorMessage={redesign.errorMessage}
                  />
                ) : null
              }
              onAudit={() => void generation.auditGeneratedPdf()}
              onTranslate={() => {
                generation.setForceTranslateToEnglish(true);
                generation.handleGenerate();
              }}
              onReset={handleResetProcess}
              onPreviewPdf={(filename) =>
                openPdfPreview(
                  generation.downloadUrl,
                  filename,
                  generation.displayName
                    ? `Tu CV adaptado · ${filename}`
                    : 'Tu CV adaptado',
                )
              }
              onDownloadPdf={(filename) =>
                void downloadPdfFile(generation.downloadUrl, filename)
              }
            />

            {/* YAML editor overlay */}
            <YamlEditorPanel
              yamlContent={yamlEditor.yamlContent}
              yamlReady={yamlEditor.yamlReady}
              onYamlChange={yamlEditor.setYamlContent}
              yamlError={yamlEditor.yamlError}
              yamlRepairing={yamlEditor.yamlRepairing}
              yamlRepairNotice={yamlEditor.yamlRepairNotice}
              hasBackup={!!yamlEditor.yamlBackup}
              status={generation.status}
              atsStatus={audit.atsStatus}
              onRender={yamlEditor.handleRenderFromYaml}
              onRegenerate={yamlEditor.handleRegenerateYaml}
              onAudit={yamlEditor.handleAuditYaml}
              onRepair={yamlEditor.handleRepairYaml}
              onRestoreBackup={yamlEditor.handleRestoreYamlBackup}
              onClose={yamlEditor.handleCloseYamlEditor}
            />

            {/* ATS + AI-tone audit results */}
            <AuditPanel
              atsStatus={audit.atsStatus}
              atsData={audit.atsData}
              atsErrorMessage={audit.atsErrorMessage}
              selectedKeywords={audit.selectedKeywords}
              onToggleKeyword={audit.toggleKeyword}
              selectedTips={audit.selectedTips}
              onToggleTip={audit.toggleTip}
              status={generation.status}
              strictEditsOnly={profile.strictEditsOnly}
              onStrictEditsOnlyChange={profile.setStrictEditsOnly}
              onRegenerateWithFeedback={generation.handleRegenerateWithFeedback}
              vacancyMatch={vacancyContext?.match ?? null}
              vacancyPrescore={vacancyContext?.prescore ?? null}
              vacancyJobTitle={vacancyContext?.job_title ?? null}
            />
          </>
        )}
          </>
        )}
      </div>

      {/* Sticky bottom — only the primary CTA lives here (spec S7, S8).
          It belongs to the generation flow: the "Vacantes" tab has its
          own CTA ("Buscar trabajo") inside the form. */}
      {tab === 'cv' && (
        <ActionBar
          status={isCoverLetter ? coverLetter.status : generation.status}
          elapsedSeconds={
            isCoverLetter ? coverLetter.elapsedSeconds : generation.elapsedSeconds
          }
          hasFile={!!profile.file}
          onGenerate={
            isCoverLetter
              ? () => coverLetter.handleGenerate()
              : generation.handleGenerate
          }
          ctaLabel={
            isCoverLetter
              ? 'Generar carta de presentación'
              : profile.translateOnly
                ? 'Traducir mi CV al inglés'
                : 'Generar CV'
          }
          ctaBusyLabel={
            isCoverLetter
              ? 'Generando la carta'
              : profile.translateOnly
                ? 'Traduciendo el CV'
                : 'Generando CV'
          }
          ctaEmptyLabel={
            isCoverLetter ? 'Subí un CV para empezar' : 'Subí un CV para empezar'
          }
          ctaAriaLabel={
            isCoverLetter
              ? 'Generar carta de presentación a partir del CV'
              : profile.translateOnly
                ? 'Traducir el CV al inglés sin adaptarlo a la vacante'
                : 'Generar CV adaptado'
          }
        />
      )}

      {/* PDF preview — over the app, never replacing it. */}
      {pdfPreview && (
        <PdfPreviewModal
          url={pdfPreview.url}
          filename={pdfPreview.filename}
          title={pdfPreview.title}
          onClose={closePdfPreview}
        />
      )}
    </div>
  );
}
