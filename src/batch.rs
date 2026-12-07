//! Resolve every selected action before consenting to any of them.
use crate::profile::{Choices, Id, Store};
use crate::{Failure, history, packages, recents, shortcut, signal};
use packages::{Consent, Fault, PackageIo, Request};
use std::io::Write;

struct Step<'a> {
    title: String,
    run: Box<dyn FnOnce() -> Result<(), Failure> + 'a>,
}

pub(crate) struct Batch<'a> {
    steps: Vec<Step<'a>>,
    vault: bool,
    purge: bool,
}

impl<'a> Batch<'a> {
    fn add(&mut self, title: impl Into<String>, work: impl FnOnce() -> Result<(), Failure> + 'a) {
        self.steps.push(Step {
            title: title.into(),
            run: Box::new(work),
        });
    }

    fn add_package(
        &mut self,
        out: &mut impl Write,
        pm: &'a impl PackageIo,
        request: Request,
    ) -> Result<(), Failure> {
        let plan = packages::plan(pm, request.clone())?;
        crate::show_plan(out, &plan, &request)?;
        if !plan.empty() {
            let needs_vault = plan.requires_vault();
            self.vault |= needs_vault;
            let consent = if needs_vault {
                Consent::VaultReady
            } else {
                Consent::General
            };
            self.add(plan.action_summary(), move || {
                Ok(packages::apply(pm, plan, consent)?)
            });
        }
        Ok(())
    }

    pub(crate) fn preview(
        out: &mut impl Write,
        choices: &Choices,
        pm: &'a impl PackageIo,
    ) -> Result<Self, Failure> {
        use Id::*;
        let on = |id| choices.enabled(id);
        writeln!(
            out,
            "\nBatch preview | {} selected | no changes made",
            choices.count()
        )?;
        if (on(StopRecents) && on(RestoreRecents)) || (on(StopThumbnails) && on(RestoreThumbnails))
        {
            return Err(Fault("Choose Stop or Restore for each recording setting, not both. No batch actions ran.".into()).into());
        }
        if on(RestorePasswordShortcut) && (on(UseKeepassShortcut) || on(RemoveOnepassword)) {
            return Err(Fault("Restoring the stock shortcut can bring back the 1Password launcher. Unselect one of the conflicting Passwords actions.".into()).into());
        }
        if on(PreventSignalPointerSnap) && on(RestoreSignalPointerSnap) {
            return Err(
                Fault("Choose either the Signal rule or its removal, not both.".into()).into(),
            );
        }
        let mut batch = Self {
            steps: Vec::new(),
            vault: false,
            purge: false,
        };

        // Keep permanent deletion last. Each package plan is separately checked
        // by the real package backend before elevation.
        if on(StopRecents) {
            let (plan, session) = recents::Stop::inspect()?;
            plan.show(out)?;
            batch.add(StopRecents.label(), move || Ok(plan.apply(session)?));
        }
        if on(RestoreRecents) {
            if let Some(plan) = recents::Plan::inspect()? {
                let session = plan.restore_session()?;
                plan.show_restore(out)?;
                batch.add(RestoreRecents.label(), move || Ok(plan.restore(session)?));
            } else {
                writeln!(out, "\nNo saved GNOME/GTK recents settings to restore.")?;
            }
        }
        if on(StopThumbnails) {
            let (plan, session) = recents::ThumbnailStop::inspect()?;
            plan.show(out)?;
            if plan.needs_change() {
                batch.add(StopThumbnails.label(), move || Ok(plan.apply(session)?));
            }
        }
        if on(RestoreThumbnails) {
            if let Some(plan) = recents::ThumbnailPlan::inspect()? {
                let session = plan.restore_session()?;
                plan.show_restore(out)?;
                batch.add(RestoreThumbnails.label(), move || {
                    plan.restore(session)?;
                    Ok(())
                });
            } else {
                writeln!(out, "\nNo saved Nautilus thumbnail settings to restore.")?;
            }
        }
        if on(InstallKeepassxc) {
            batch.add_package(out, pm, Request::InstallKeePass)?;
        }
        for (id, change) in [
            (UseKeepassShortcut, shortcut::Change::Use),
            (RestorePasswordShortcut, shortcut::Change::Restore),
        ] {
            if on(id) {
                if let Some(plan) = shortcut::Plan::inspect(change)? {
                    if change == shortcut::Change::Use && !on(InstallKeepassxc) {
                        shortcut::require_keepass(pm)?;
                    }
                    plan.show(out)?;
                    batch.add(change.title(), move || plan.apply(pm));
                } else {
                    writeln!(
                        out,
                        "\n{}: already in the requested file state.",
                        change.title()
                    )?;
                }
            }
        }
        // The shortcut verifies the loader seen at preview. Edit that loader
        // only after the shortcut step has used its snapshot.
        for (id, change) in [
            (PreventSignalPointerSnap, signal::Change::Enable),
            (RestoreSignalPointerSnap, signal::Change::Restore),
        ] {
            if on(id) {
                if let Some(plan) = signal::preview(out, change)? {
                    batch.add(id.label(), move || Ok(plan.apply()?));
                }
            }
        }
        if on(RemoveOnepassword) {
            batch.add_package(out, pm, Request::RetireOnePassword)?;
        }
        let optional: std::collections::BTreeSet<_> = Id::CATEGORIES[0]
            .iter()
            .copied()
            .filter(|id| on(*id))
            .filter_map(Id::package)
            .map(str::to_owned)
            .collect();
        if !optional.is_empty() {
            batch.add_package(out, pm, Request::RemoveOptional(optional))?;
        }
        for (id, kind) in [
            (PurgeRecents, history::Kind::Recents),
            (PurgeThumbnails, history::Kind::Thumbnails),
        ] {
            if on(id) {
                let plan = history::Plan::inspect(kind)?;
                plan.show(out)?;
                if !plan.is_empty() {
                    batch.purge = true;
                    batch.add(id.label(), move || Ok(plan.apply()?));
                }
            }
        }
        Ok(batch)
    }

    pub(crate) fn finish(
        self,
        out: &mut impl Write,
        store: &mut Store,
        choices: &Choices,
    ) -> Result<u8, Failure> {
        crate::safe_apply()?;
        if self.steps.is_empty() {
            writeln!(
                out,
                "\nNo changes to apply. Use S in the checklist to save choices."
            )?;
            return Ok(0);
        }
        writeln!(
            out,
            "\nApply {} operation(s). Earlier changes are not undone if a later one fails.",
            self.steps.len()
        )?;
        if self.vault {
            writeln!(
                out,
                "Only continue if KeePassXC already opens your vault and you checked recovery access."
            )?;
        }
        if self.purge {
            writeln!(
                out,
                "This batch permanently deletes the previewed history files. There is no undo."
            )?;
        }
        let expected = match (self.vault, self.purge) {
            (false, false) => "APPLY",
            (true, false) => "VAULT READY",
            (false, true) => "PURGE",
            (true, true) => "VAULT READY AND PURGE",
        };
        let prompt = format!("Type {expected} to apply, or Enter to cancel: ");
        if crate::fresh_confirmation(out, &prompt)? != expected {
            writeln!(out, "Cancelled. No batch actions ran.")?;
            return Ok(crate::DECLINED);
        }
        store.save(choices)?;
        for (prior, step) in self.steps.into_iter().enumerate() {
            writeln!(out, "\nApplying: {}", step.title)?;
            out.flush()?;
            if let Err(err) = (step.run)() {
                writeln!(
                    out,
                    "Stopped at: {}\n{prior} earlier operation(s) verified; later steps did not run.",
                    step.title
                )?;
                writeln!(
                    out,
                    "Check the stopped operation before retrying; it may have changed part of its target."
                )?;
                out.flush()?;
                return Err(err);
            }
            writeln!(out, "Verified: {}", step.title)?;
        }
        writeln!(out, "\nBatch complete. Choices saved to selections.json.")?;
        if choices.enabled(Id::InstallKeepassxc) {
            writeln!(out, "{}", crate::VAULT_NEXT)?;
            writeln!(out, "Review the Passwords binding: a-la-carchy shortcut")?;
        }
        Ok(0)
    }
}

pub(crate) fn profile(out: &mut impl Write, apply: bool) -> Result<u8, Failure> {
    if apply {
        crate::safe_apply()?;
    }
    let (mut store, choices) = Store::open()?;
    let plan = Batch::preview(out, &choices, &packages::Pacman)?;
    if apply {
        plan.finish(out, &mut store, &choices)
    } else {
        writeln!(out, "\nPreview only. No batch actions ran.")?;
        Ok(0)
    }
}
