import type { Message, MessageKey } from './de.js';

/**
 * English dictionary.
 *
 * Fully complete since Phase L: `uebersetzen.spec.ts` checks that every key of the German reference is present here, with the same placeholders and plural forms. British English (`en-GB`), gender-neutral. If a key was missing, `t()` showed the German text — visible instead of empty.
 */
export const en: Record<MessageKey, Message> = {
	// General
	'app.name': 'unname',
	'common.close': 'Close',
	'common.cancel': 'Cancel',
	'common.confirm': 'Confirm',
	'common.loads': 'Loading …',
	'common.copied': 'Copied',
	'common.change': 'Change',
	'common.remove': 'Remove',
	'common.view': 'View',
	'common.edit': 'Edit',
	'common.moreSettings': 'More settings',
	'common.standard': 'Default',
	'common.back': 'Back',
	'common.copy': 'Copy',

	// On-demand help
	'help.show': 'Show help',
	'help.title': 'Help',
	'help.masking.methods':
		'Pseudonymisation lets you restore names using the local mapping table, for example in an AI reply. Anonymisation permanently masks the details you select.',
	'help.history.retention': {
		one: 'Entries are deleted after one day, together with the stored copies of the originals. You can change this under Settings › History.',
		other:
			'Entries are deleted after {n} days, together with the stored copies of the originals. You can change this under Settings › History.'
	},
	'help.history.never':
		'Entries stay, with the stored copies of the originals, until you delete them. You can change this under Settings › History.',
	'help.review.code': 'Click a code to keep that spot. Hovering over it shows the original.',
	'help.review.mark':
		'Something missing? Select the text – a small menu only asks what kind it is.',
	'help.review.mark.page':
		'Something missing? Drag across the words – double-click takes a word, triple-click the line.',
	'help.restore.storage': 'The reply is translated in memory only and never stored.',
	'help.restore.view':
		'The reply is translated in memory only and never stored. You can paste further replies here at any time.',
	'help.saved.originals':
		'Your originals stay unchanged. Each save puts the masked copies in a new folder. Choose “Open folder” to go there.',
	'help.copied.text':
		'Switch between the masked version and the original here. Both stay encrypted on this device until the entry is deleted.',
	'help.saved.answer':
		'Sent the protected text to ChatGPT & co.? Paste the reply here – <<PERSON_ba903855>> turns back into the real name. Works days later too, with codes from all entries.',

	// Desktop updates
	'updates.title': 'App updates',
	'updates.version': 'Installed version {version}',
	'updates.current': 'unname is up to date.',
	'updates.available': 'Version {version} is available.',
	'updates.check': 'Check for updates',
	'updates.checking': 'Checking for updates…',
	'updates.source': 'New versions are published on GitHub Releases.',
	'updates.store.text': 'The Microsoft Store installs updates for you.',
	'updates.store.open': 'Open in Microsoft Store',
	'updates.store.openFailed': 'Could not open the Microsoft Store.',
	'updates.store.second':
		'There is a second copy of unname on this PC: version {version} from an installer file. Both have the same name in the Start menu and in the Windows list of apps. In that list, the second copy has the publisher “unname contributors”.',
	'updates.onLaunch': 'Check for updates on launch',
	'updates.privacy':
		'unname checks GitHub for the latest version. Your documents stay on this device. You choose when to download and install updates.',
	'updates.download': 'Download update {version}',
	'updates.downloading': 'Downloading update… {percent}%',
	'updates.restart': 'Install and restart',
	'updates.installing': 'Installing update…',
	'updates.confirm': 'Restart unname?',
	'updates.unsaved':
		'Unsaved text and replies will be lost when unname restarts. Copy or save them first.',
	'updates.external': 'Version {version} on GitHub',
	'updates.releases': 'Open GitHub Releases',
	'updates.openFailed': 'Could not open GitHub Releases.',
	'updates.checkFailed': 'Could not check GitHub for the latest version. Try again later.',
	'updates.verification': 'The update failed verification. The file was discarded.',
	'updates.downloadFailed':
		'The update could not be downloaded. Check your connection and free disk space.',
	'updates.installFailed':
		'Could not install the update. Try again or download the release from GitHub.',
	'updates.busy': 'Wait for processing and downloads to finish before restarting.',

	// Sidebar and history
	'sidebar.collapse': 'Collapse sidebar',
	'sidebar.expand': 'Expand sidebar',
	'sidebar.new': 'New',
	'sidebar.settings': 'Settings',
	'historyList.title': 'History',
	'historyList.today': 'Today',
	'historyList.yesterday': 'Yesterday',
	'historyList.empty': 'Nothing in your history yet.',
	'historyList.files': { one: 'One file', other: '{n} files' },
	'historyList.filesOf': '{n} of {total} files',
	'historyList.status.processing': 'checking',
	'historyList.status.review': 'to review',
	'historyList.status.saved': 'saved',
	'historyList.status.copied': 'copied',
	'historyList.status.failed': 'failed',
	'historyList.status.irreversible': 'permanently masked',
	'historyList.status.level3': 'anonymous',
	'historyList.status.changed': 'changed since saving',
	'historyList.notice.size': '{size} stored',
	'historyList.notice.deletion': 'Deletion on {date}',
	'historyList.notice.never': 'No automatic deletion',
	'historyList.text': 'Text',
	'historyList.restorations': { one: 'one translation back', other: '{n} translations back' },
	'historyList.error': 'Your history is not available right now.',

	// history: navigation and overview
	'history.title': 'History',
	'history.nav.label': 'Entries',
	'history.nav.count': { one: '{label}, one entry', other: '{label}, {n} entries' },
	'history.scope.open': 'Open',
	'history.scope.completed': 'Completed',
	'history.scope.all': 'All entries',
	'history.recent': 'Recently created',
	'history.status.processing': 'Processing',
	'history.status.review': 'To review',
	'history.status.failed': 'Error',
	'history.status.changed': 'Changed since saving',
	'history.status.partlySaved': '{n} of {total} saved',
	'history.status.saved': 'Saved',
	'history.status.copied': 'Copied',
	'history.format.scan': '{format} scan',
	'history.format.more': { one: '+ one more', other: '+ {n} more' },
	'history.pages': { one: 'one page', other: '{n} pages' },
	'history.extent.empty': 'No files',
	'history.reference': 'Reference',
	'history.result.shown': { one: 'One', other: '{n}' },
	'history.result.filtered': { one: '{shown} of one entry', other: '{shown} of {n} entries' },
	'history.search.label': 'Search by title, reference, date or format',
	'history.search.placeholder': 'Title, reference, date, format …',
	'history.search.clear': 'Clear search',
	'history.sort.label': 'Sort order',
	'history.sort.newest': 'Newest first',
	'history.sort.oldest': 'Oldest first',
	'history.column.entry': 'Entry',
	'history.column.extent': 'Extent',
	'history.column.created': 'Created',
	'history.column.status': 'Status',
	'history.column.actions': 'Actions',
	'history.exact': 'Exact reference match',
	'history.more': 'Show more',
	'history.loading': 'Loading history …',
	'history.empty.none':
		'Nothing in your history yet. Documents you add and texts you mask appear here.',
	'history.empty.open': 'Nothing is open right now.',
	'history.empty.completed': 'Nothing completed yet.',
	'history.empty.search':
		'No matching entries. Your history knows title, reference, date and format, but no file names.',
	'history.error.initial': 'Your history could not be loaded.',
	'history.error.stale':
		'Your history could not be refreshed just now. Showing the last known state.',
	'history.retry': 'Try again',
	'history.back': 'Back to history',
	'history.info.label': 'Details for {title} #{reference}',
	'history.info.storage': 'Storage',
	'history.info.storageUnknown': 'Storage use not known right now',
	'history.openFolder': 'Open folder for {title} #{reference}',
	'history.restore': 'Translate a reply back for {title} #{reference}',
	'history.restore.irreversible': 'Anonymised, cannot be translated back: {title} #{reference}',
	'history.rename.action': 'Rename {title} #{reference}',
	'history.rename.title': 'Rename entry',
	'history.rename.description':
		'The title only helps you find the entry again and changes nothing in the document. The reference #{reference} stays.',
	'history.rename.field': 'Title',
	'history.rename.save': 'Rename',
	'history.rename.blank': 'Please enter a title.',
	'history.rename.tooLong': 'The title can have at most {n} characters.',
	'history.rename.failed': 'Renaming did not work. Please try again.',
	'history.rename.done': 'Renamed to “{title}”.',
	'history.rename.doneHidden': 'Renamed to “{title}”. The entry no longer matches your search.',

	// state of local processing (Fail-Closed-Gate)
	'gate.starts.title': 'Getting ready',
	'gate.starts.text':
		'Detection is starting. You can already add documents – they are processed as soon as it is ready.',
	'gate.failure.title': 'Not available right now',
	'gate.failure.text':
		'Adding, saving and copying are locked until local processing responds again. Anything already loaded stays visible.',
	'gate.outside.title': 'Outside the app',
	'gate.outside.text':
		'This view is running without the app. Nothing is processed here – adding, saving and copying stay locked.',
	'gate.restart': 'Restart',
	'gate.setup.title': 'Setup pending',
	'gate.setup.text':
		'The recognition models are still missing. History and translating back already work; to add documents, please set up once.',
	'gate.setup.open': 'Set up',

	// Home (Board “1 · New”)
	'start.input': 'What should be protected?',
	'start.input.documents': 'Documents',
	'start.input.text': 'Text',
	'start.mask.saveError': 'The masking applies now, but could not be saved as your default.',
	'start.example.original': 'Invoice.pdf',
	'start.example.protected': 'Invoice_protected.pdf',
	'start.example.salutation': 'Ms',
	'start.example.name': 'Sabine Hofer',
	'start.example.iban': 'IBAN',
	'start.example.place': 'Vienna',
	'start.example.date': '3 April 2026',
	'start.example.placeholder.name': '[Name]',
	'start.example.placeholder.iban': '[IBAN]',
	'start.example.placeholder.place': '[Place]',
	'start.example.placeholder.date': '[Date]',

	// text mode
	'text.input': 'Your text',
	'text.input.placeholder': 'Paste or type text here – an email or a chat message, for example.',
	'text.insert': 'Paste from clipboard',
	'text.clipboard.empty': 'There is no text on the clipboard.',
	'text.output.reversible': 'Pseudonymised',
	'text.output.irreversible': 'Permanently masked',
	'text.live': 'updates as you type',
	'text.running': 'updating …',
	'text.empty': 'Your masked text appears here.',
	'text.questions.no': 'no questions',
	'text.questions.masked': {
		one: 'One uncertain spot masked as a precaution',
		other: '{n} uncertain spots masked as a precaution'
	},
	'text.restore': 'Translate a reply back',
	'text.restore.error': 'Translating back could not be opened. Please try again.',
	'text.codes.error':
		'The text is copied, but its codes could not be stored. Please try again with “Copy”.',
	'text.copied': 'Copied. {count}. Please check it before you share it.',
	'text.copy.error': 'Copying did not work. Please try again.',
	'text.clipboard.error': 'The text could not be put on the clipboard. Please copy again.',
	'text.error': 'The text could not be masked right now.',
	'text.tooLarge': 'The text is too long for text mode. Dropped in as a file, it works.',
	'text.notice':
		'Ideal for emails and chat messages. The same name gets the same code as in your documents – so translating back works too. When you copy, the text stays encrypted in the history.',

	// entry
	'entry.files': 'Files',
	'entry.rejected': 'Not accepted',
	'entry.partialImport': 'Some files were skipped. See the overview for details.',
	'entry.notFound': 'This entry no longer exists. It may have been deleted or have expired.',
	'entry.error': 'The entry could not be loaded right now.',
	'entry.flushFailed': 'The latest changes could not be saved. Please try again.',
	'file.ready': 'ready to review',
	'file.photo': 'Photo of a document',
	'file.previousFound': { one: 'One spot found so far', other: '{n} spots found so far' },
	'file.cancelled': 'cancelled',
	'file.expired': 'expired',
	'file.unavailable': 'no longer readable',

	// Reasons for rejected files (`#lib/inputs/rejection.ts`)
	'rejection.format': 'This format is not supported.',
	'rejection.tooLarge': 'The file is larger than 50 MB.',
	'rejection.empty': 'The file contains no text.',
	'rejection.unreadable': 'The file could not be read.',
	'rejection.damaged': 'The file is damaged.',
	'rejection.damaged.tip': 'Check whether it opens in another program, and save it again there.',
	'rejection.password': 'The file is protected with a password.',
	'rejection.password.tip': 'Save a copy without a password and add that one.',
	'rejection.oldOffice': 'This Office format is not supported.',
	'rejection.oldOffice.tip': 'Save texts in Word as .docx and tables in Excel as .xlsx.',
	'rejection.encoding': 'The characters of this text file cannot be read.',
	'rejection.encoding.tip': 'Save the file with the encoding UTF-8.',
	'rejection.tooManyPages': 'The PDF file has too many pages.',
	'rejection.tooManyPages.tip': 'Split it into several files.',
	'rejection.embedded': 'The Word file contains embedded content such as charts or tables.',
	'rejection.embedded.tip': 'Remove it in Word, or save the file as a PDF.',
	'rejection.footnotes': 'The Word file contains footnotes or endnotes.',
	'rejection.footnotes.tip': 'Save the file as a PDF in Word.',
	'rejection.formFields': 'The Word file contains form fields.',
	'rejection.formFields.tip': 'Save the file as a PDF in Word.',
	'rejection.trackedChanges': 'The Word file contains tracked changes.',
	'rejection.trackedChanges.tip': 'Accept or reject the changes in Word and save the file.',
	'rejection.comments': 'The Word file contains comments.',
	'rejection.comments.tip': 'Delete the comments in Word and save the file.',
	'rejection.textBoxes': 'The Word file contains text boxes.',
	'rejection.textBoxes.tip': 'Save the file as a PDF in Word.',
	'rejection.ocr': 'Text recognition for scans is not available right now.',
	'rejection.analysis': 'Detection failed.',
	'ocr.notice':
		'Scans and photos need text recognition. Load it under Models & storage, then try again.',
	'ocr.notice.program':
		'The program for text recognition is missing from this installation, so scans and photos cannot be read. Reinstall unname to add it.',
	'ocr.load': 'Load text recognition',
	'rejection.notProvided': 'The file could not be handed to local processing.',
	'rejection.otherwise': 'The file was not accepted.',
	'rejection.storage': 'The file could not be stored safely in the app. Is the disk full?',
	'rejection.cloud':
		'The file is only in iCloud and is downloading now – drop it in again in a moment.',

	// Restore translation (Board “5 · AI answer restored”)
	'restore.navigation': 'Navigation',
	'restore.overview': 'Overview',
	'restore.title': 'Translate a reply back',
	'restore.text':
		'Paste the reply from the AI. The codes are replaced using the shared translation table – including codes from earlier entries.',
	'restore.input': 'Reply from the AI',
	'restore.kind': 'Type of input',
	'restore.kind.text': 'Text',
	'restore.kind.file': 'File',
	'restore.clear': 'Clear',
	'restore.placeholder': 'Paste the reply from the AI here …',
	'restore.output': 'With real names',
	'restore.mark': 'Highlight inserted spots',
	'restore.empty': 'The reply with the real names appears here.',
	'restore.running': 'translating back …',
	'restore.error': 'The codes could not be translated back right now.',
	'restore.tooLarge': 'The reply is too long. As a file, it works.',
	'restore.count': 'Count',
	'restore.codes': { one: 'One place', other: '{n} places' },
	'restore.replaced': 'replaced',
	'restore.here': { one: 'One from here', other: '{n} from here' },
	'restore.from': { one: 'One from »{title}«', other: '{n} from »{title}«' },
	'restore.further': { one: 'One from other entries', other: '{n} from other entries' },
	'restore.earlier': { one: 'One from an earlier entry', other: '{n} from earlier entries' },
	'restore.changed': {
		one: 'One of them spelled differently',
		other: '{n} of them spelled differently'
	},
	'restore.unknown': { one: 'One unknown', other: '{n} unknown' },
	'restore.unknown.reason': 'not in the translation table: another device or an older key',
	'restore.unsure': { one: 'One name unclear', other: '{n} names unclear' },
	'restore.unsure.reason': 'only part of an invented name: please check and replace it yourself',
	'restore.noCode': 'Nothing found – there is nothing in the reply to translate back.',
	'restore.asFile': 'Save as file',
	'restore.asFile.title': 'Save reply with real names',
	'restore.asFile.name': 'Reply_with_names.txt',
	'restore.saved': 'Saved.',
	'restore.saveError': 'The reply could not be saved.',
	'restore.copied': 'Copied – with the real names.',
	'restore.copied.local': {
		one: 'Copied – only on this Mac, removed again in one minute.',
		other: 'Copied – only on this Mac, removed again in {n} minutes.'
	},
	'restore.file.drop': 'Drag the file from the AI here',
	'restore.file.formats':
		'Word, Excel, Markdown or text. Codes and invented names are replaced directly in the file; the formatting stays.',
	'restore.file.select': 'Choose file',
	'restore.file.dialog': 'Choose the file from the AI',
	'restore.file.running': 'Translating the file back …',
	'restore.file.byAi': 'from the AI',
	'restore.file.found': {
		zero: 'no place found',
		one: 'One place found',
		other: '{n} places found'
	},
	'restore.file.new': 'New file. The original AI file is preserved.',
	'restore.file.savedIn': 'saved in {place}',
	'restore.file.noNew': 'No known code – no new file is created.',
	'restore.file.open': 'Open',
	'restore.file.saveUnder': 'Save as …',
	'restore.file.saveDialog': 'Save file with real names',
	'restore.file.preview': 'Preview',
	'restore.file.shortened': 'The preview shows the beginning; the file contains everything.',
	'restore.file.several': 'One file is translated back at a time – here, the first one.',
	'restore.file.notReplaceable': {
		one: 'One code sits in a place that cannot be replaced safely (such as a field or sheet name).',
		other: '{n} codes sit in places that cannot be replaced safely (such as fields or sheet names).'
	},
	'restore.file.saved': 'Saved – the file from the AI is unchanged.',
	'restore.file.openError': 'The file could not be opened.',
	'restore.file.error.format':
		'This format cannot be translated back. Word, Excel, Markdown and text are possible.',
	'restore.file.error.content':
		'Excel files with charts or images cannot be written back unchanged.',
	'restore.file.error.read': 'The file could not be read.',
	'restore.file.error.encoding': 'The file is not UTF-8 text.',
	'restore.file.error.empty': 'The file is empty.',
	'restore.file.error.large': 'The file is larger than 50 MiB.',
	'restore.file.error.expired':
		'The translated file is no longer available. Please drop the file from the AI in again.',
	'restore.file.error.same':
		'The file from the AI is never overwritten – please choose a different name.',
	'restore.file.error.ready': 'Local processing is not responding right now.',
	'restore.file.error.otherwise': 'The file could not be translated back.',
	'restore.file.error.cloud':
		'The file is only in iCloud and is downloading now – choose it again in a moment.',
	'restore.file.cloud.title': 'Save to a synced folder?',
	'restore.file.cloud.text':
		'The chosen folder is in iCloud Drive or a cloud service. The file contains the real names.',
	'restore.file.cloud.sequence.sync': 'The file with real names is synced and leaves this device.',
	'restore.file.cloud.sequence.devices': 'It appears on every device signed in to this account.',
	'restore.file.cloud.go': 'Save anyway',

	// Labels — the sidecar assigns them (`#lib/sidecar/result-policy.ts`)
	'label.reversible': 'Pseudonymised',
	'label.reversible.explanation':
		'Codes instead of names. The real names can be restored using the translation table.',
	'label.reversible.technicalTerm': 'Pseudonymisation',
	'label.irreversible': 'Permanently masked',
	'label.irreversible.explanation':
		'Placeholders instead of names, not recoverable. Places and dates may still give clues.',
	'label.irreversible.technicalTerm': 'Redaction – not yet anonymous',
	'label.level3': 'Anonymous',
	'label.level3.explanation':
		'Absolute anonymisation also masks places and dates. A file receives this label when the residual risk check finds no remaining clues and no unchecked picture is left.',
	'label.level3.technicalTerm': 'Anonymisation (only without findings)',
	'label.inReviewReport': 'In the review report: {technicalTerm}',
	'label.inventedNames': 'contains invented names',

	// masking
	'masking.title': 'Masking',
	'masking.kind': 'Type of masking',
	'masking.help': 'Explain masking methods',
	'masking.adjust': 'Adjust masking',
	'masking.reversible': 'Pseudonymisation',
	'masking.reversible.short': 'recoverable',
	'masking.irreversible': 'Anonymisation',
	'masking.irreversible.short': 'not recoverable',
	'masking.all': 'Absolute anonymisation',
	'masking.all.from': 'Mask everything – including places and dates.',
	'masking.all.on':
		'Everything is masked, including places and dates. »Anonymous« only appears on the file once the residual risk check finds nothing more.',
	'masking.whatGetsMasked': 'What is masked',
	'masking.personDetails': 'Personal details',
	'masking.circumstances': 'Circumstances',
	'masking.circumstances.label': 'Circumstances:',
	'masking.applies.new': 'Applies to everything new – can be changed while reviewing.',
	'masking.applies.onlyHere': {
		one: 'Applies to this file only.',
		other: 'Applies to these {n} files only.'
	},
	'masking.asStandard': 'Set as default',
	'masking.asStandard.ok': 'Now also applies to everything new.',
	'masking.asStandard.error': 'The default could not be saved right now.',
	'masking.places': {
		zero: 'No spot masked',
		one: 'One spot masked',
		other: '{n} spots masked'
	},
	'masking.always': 'always',
	'masking.whatHappens': 'What is masked?',
	'masking.style': 'What does the replacement look like?',
	'masking.style.short': 'Replacement',
	'masking.style.codes': 'Codes',
	'masking.style.codes.explanation': 'unique and recoverable',
	'masking.style.surrogates': 'Invented names',
	'masking.style.surrogates.explanation': 'read naturally, stay recoverable',
	'masking.style.placeholder': 'Placeholders',
	'masking.style.placeholder.explanation': 'the kind of detail stays recognisable',
	'masking.style.mask': 'Black out',
	'masking.style.mask.explanation': 'length stays, content does not',
	'masking.style.remove': 'Remove',
	'masking.style.remove.explanation': 'the spot disappears entirely',

	// categories — chip, singular in menu title, plural in “Keep all …”
	'detection.single.finance_ids': 'One account, ID or access detail',
	'detection.single.names': 'One name or birth date',
	'detection.single.addresses': 'One address',
	'detection.single.contact': 'One contact',
	'detection.single.numbers': 'One customer or file number',
	'detection.single.web': 'One web address',
	'detection.single.organizations': 'One company',
	'detection.single.locations': 'One place',
	'detection.single.dates': 'One date',
	'detection.single.other_indirect': 'One other characteristic',
	'category.finance_ids': 'Account, ID & access data',
	'category.names': 'Names & birth dates',
	'category.addresses': 'Addresses',
	'category.contact': 'Phone & email',
	'category.numbers': 'Customer & file numbers',
	'category.web': 'Web addresses',
	'category.organizations': 'Companies',
	'category.locations': 'Places',
	'category.dates': 'Dates',
	'category.other_indirect': 'Other characteristics',
	'category.finance_ids.one': 'Account or ID data',
	'category.names.one': 'Name',
	'category.birthDate.one': 'Date of birth',
	'category.addresses.one': 'Address',
	'category.contact.one': 'Contact',
	'category.numbers.one': 'Number',
	'category.web.one': 'Web address',
	'category.organizations.one': 'Company',
	'category.locations.one': 'Place',
	'category.dates.one': 'Date',
	'category.other_indirect.one': 'Characteristic',
	'category.finance_ids.plural': 'account, ID & access data',
	'category.names.plural': 'names & birth dates',
	'category.addresses.plural': 'addresses',
	'category.contact.plural': 'phone numbers & emails',
	'category.numbers.plural': 'customer & file numbers',
	'category.web.plural': 'web addresses',
	'category.organizations.plural': 'companies',
	'category.locations.plural': 'places',
	'category.dates.plural': 'dates',
	'category.other_indirect.plural': 'other characteristics',

	// questions and decisions (Board “Components”)
	'question.suspicion.names': 'Possible name',
	'question.suspicion.birthDate': 'Possible date of birth',
	'question.suspicion.phone': 'Phone number?',
	'question.suspicion.email': 'Possible email',
	'question.suspicion.contact': 'Contact details?',
	'question.suspicion.addresses': 'Possible address',
	'question.suspicion.numbers': 'Reference number?',
	'question.suspicion.web': 'Web address?',
	'question.suspicion.finance_ids': 'ID number?',
	'question.suspicion.organizations': 'Possible company',
	'question.suspicion.locations': 'Possible place',
	'question.suspicion.dates': 'Possible date',
	'question.suspicion.other_indirect': 'Personal detail?',
	'question.uncertain.names': 'Check name',
	'question.uncertain.birthDate': 'Check date of birth',
	'question.uncertain.phone': 'Check phone',
	'question.uncertain.email': 'Check email',
	'question.uncertain.contact': 'Check contact',
	'question.uncertain.addresses': 'Check address',
	'question.uncertain.numbers': 'Check reference',
	'question.uncertain.web': 'Check URL',
	'question.uncertain.finance_ids': 'Check ID',
	'question.uncertain.organizations': 'Check company',
	'question.uncertain.locations': 'Check place',
	'question.uncertain.dates': 'Check date',
	'question.uncertain.other_indirect': 'Check detail',
	'question.mask': 'Mask',
	'question.keep': 'Keep',
	'question.suggestion': 'Suggestion',
	'question.localAi': 'Local AI',
	'question.safety': '{percent} %',
	'question.show': 'Show “{value}” in the document',
	'question.number': 'Question {n}',
	'question.staysAsIs': 'stays as is',
	'question.isMasked': 'will be masked',
	'question.maskAnyway': 'Mask anyway',
	'question.anywayKeep': 'Keep anyway',
	'ai.label.person': 'Probably a person’s name',
	'ai.label.organization_or_product': 'Probably a company or product',
	'ai.label.location': 'Probably a place',
	'ai.label.term': 'Probably a term, not a name',
	'ai.uncertain': 'Unsure – please decide yourself',
	'ai.short.person': 'Name',
	'ai.short.organization_or_product': 'Company or product',
	'ai.short.location': 'Place',
	'ai.short.term': 'Term, not a name',
	'ai.rationale': '{short} ({percent}%)',
	'question.open': { one: 'One open question', other: '{n} open questions' },

	// codes in document
	'code.original': 'Original: {text}',
	'code.onlyHereKeep': 'Keep here only',
	'code.allKeep': 'Keep all {category}',
	'code.maskAgain': 'Mask again',
	'code.places': { one: 'one spot', other: '{n} spots' },
	'code.maskAll': 'Mask all {category}',
	'code.caption': '{kind}: {original}',
	'code.removed': 'Removed',

	// menu at a place
	'menu.addedLater': 'Added by you',
	'menu.adjusted': 'Adjusted by you',
	'menu.notMask': 'Stop masking',
	'menu.undoAdjustment': 'Undo adjustment',
	'menu.byYouMasked': 'Masked by you',
	'menu.byYouKeep': 'Kept by you',
	'menu.byAiMasked': 'Masked by the local AI',
	'menu.byAiKeep': 'Kept by the local AI',
	'menu.stayAsIs': '{category} stay as they are',

	// selection menu (add missing place)
	'selection.title': 'Mask »{text}« as well',
	'selection.kind': 'Kind of detail',
	'selection.kind.name': 'Name',
	'selection.kind.place': 'Place',
	'selection.kind.company': 'Company',
	'selection.kind.number': 'Number',
	'selection.kind.other': 'Other',
	'selection.everywhere': {
		one: 'Will be masked in one spot.',
		other: 'Will be masked in all {n} spots.'
	},
	'selection.everywhere.files': 'Will be masked in all {n} spots across {files} files.',
	'selection.covered': {
		one: 'One of them is already detected.',
		other: '{n} of them are already detected.'
	},
	'selection.mask': 'Mask',
	'selection.expand.title': 'Mask »{text}« as one spot',
	'selection.expand': 'Extend spot',
	'selection.shorten.title': 'Mask only »{text}«',
	'selection.shorten': 'Adjust spot',
	'selection.search': 'What else should be masked?',
	'selection.search.placeholder': 'Text from the document',
	'selection.noOccurrence': 'Does not occur as a whole word in this entry.',
	'selection.result': {
		zero: 'All occurrences were already masked or decided.',
		one: 'One additional spot masked.',
		other: '{n} additional spots masked.'
	},
	'selection.result.files': '{n} additional spots masked in {files} files.',
	'addendum.invalid': 'Please select a piece of text first.',
	'addendum.overlaps': 'The selection overlaps a spot that is already masked or decided.',
	'addendum.unknown': 'This spot is no longer known.',
	'addendum.unchanged': 'The spot is already marked exactly like this.',
	'addendum.several': 'The selection touches several spots. Please adjust them one at a time.',

	// detection running (Board “2 · Detection running”)
	'detection.title': 'Checking …',
	'detection.text':
		'Usually this takes only seconds. You can review the first file while the rest is still running.',
	'detection.done.title': 'Ready to review',
	'detection.done.text':
		'All files have been checked. Now look at what will be masked – and decide the open spots.',
	'detection.failed.title': 'That did not work',
	'detection.failed.text':
		'None of the files could be checked. The reasons are shown next to the files.',
	'detection.masking': 'Masking: {kind}',
	'detection.masking.standard': 'Masking: {kind} (your default)',
	'detection.review': 'Review',
	'detection.cancelled': 'Detection was cancelled.',
	'detection.cancelError': 'Cancelling did not work. Please try again.',
	'phase.extraction': 'Reading text',
	'phase.ocr': 'Reading text from the image',
	'phase.master_data': 'Matching name lists',
	'phase.rules': 'Checking numbers',
	'phase.ner': 'Detecting names',
	'phase.suspicion': 'A last look at anything unusual',

	// review (Board “3 · Review”)
	'review.document': 'Document',
	'review.files': 'Files',
	'review.toTheOverview': 'Back to overview',
	'review.further': 'Add more documents',
	'review.cursor': 'Tool',
	'review.cursor.select': 'Select text and extend masks',
	'review.cursor.redact': 'Redact area',
	'review.cursor.notice':
		'Drag a rectangle to permanently redact an area. Its contents cannot be restored.',
	'review.limitedDetection':
		'Limited detection on this device: a smaller model looks for names, companies and places and misses more. Please read the document yourself.',
	'review.removedPictures': {
		one: 'This Word file contains a picture. unname cannot check it and leaves it out of the copy. If it should stay visible, save the file as a PDF in Word.',
		other:
			'This Word file contains {n} pictures. unname cannot check them and leaves them out of the copy. If they should stay visible, save the file as a PDF in Word.'
	},
	'review.removedPictures.workbook': {
		one: 'This Excel file contains a picture, a chart or a text box. unname cannot check it and leaves it out of the copy.',
		other:
			'This Excel file contains {n} pictures, charts or text boxes. unname cannot check them and leaves them out of the copy.'
	},
	'review.pictures': {
		one: 'One picture was not checked. A logo or photo can show whom the document is about.',
		other: '{n} pictures were not checked. Logos and photos can show whom the document is about.'
	},
	'review.redaction.remove': 'Remove redaction',
	'review.redaction.remove.title': 'Remove redaction?',
	'review.redaction.remove.text': 'The area will be visible again. Other masks will stay in place.',
	'saved.redactions': {
		one: 'one area permanently redacted',
		other: '{n} areas permanently redacted'
	},
	'review.bar': 'View and masking',
	'review.view': 'View',
	'review.view.result': 'Result',
	'review.view.result.title': 'Result – this is what the file will look like',
	'review.view.sideBySide': 'Side by side',
	'review.view.sideBySide.title': 'Original and result, paragraph by paragraph',
	'review.view.original': 'Original',
	'review.view.original.title': 'Original – or hold down the space bar',
	'review.appearance': 'Layout',
	'review.appearance.page': 'Page',
	'review.appearance.page.title': 'Page – the document as it looks',
	'review.appearance.pageFaithful': 'Print layout',
	'review.appearance.pageFaithful.title': 'Print layout – pages as a layout engine sets them',
	'review.pageFaithful.engine': 'Pages set with {engine}. Breaks may differ from Word.',
	'review.pageFaithful.sets': 'setting pages again …',
	'review.pageFaithful.loads': 'Setting pages …',
	'review.pageFaithful.error': 'The pages could not be set. The document is shown as “Page”.',
	'review.pageFaithful.unlocated': {
		one: 'One spot is not marked here – the engine set its paragraph differently. “Page” or “Text” shows it.',
		other:
			'{n} spots are not marked here – the engine set their paragraphs differently. “Page” or “Text” shows them.'
	},
	'review.header.sideBySide.pageFaithful': 'Original and result, page by page – breaks may shift',
	'review.appearance.text': 'Text',
	'review.appearance.text.title': 'Text – just the text, paragraph by paragraph',
	'review.page': 'Page {n} of {total}',
	'review.page.error': 'The page image could not be loaded.',
	'review.page.hidden': 'Invisible text',
	'review.page.hidden.title': 'Invisible text – not visible in the original but part of the file',
	'review.page.result': 'Result, page {n} of {total}',
	'review.flow': 'Word document',
	'review.flow.original': 'Original Word document',
	'review.flow.result': 'Masked Word document',
	'review.flow.error': 'The document could not be displayed. It is shown as text.',
	'review.flow.fonts': {
		one: 'The font {names} is missing on this device and has been substituted – lines and pages may break differently than in Word.',
		other:
			'The fonts {names} are missing on this device and have been substituted – lines and pages may break differently than in Word.'
	},
	'review.flow.simplified': {
		one: 'One paragraph is shown simplified – its formatting could not be matched reliably.',
		other: '{n} paragraphs are shown simplified – their formatting could not be matched reliably.'
	},
	'review.header.sideBySide.flow': 'Original and result, page by page',
	'review.grid': 'Table {name}',
	'review.grid.original': 'Original sheet {name}',
	'review.grid.sheets': 'Sheets',
	'review.grid.hidden': 'hidden',
	'review.grid.conditional':
		'This sheet uses conditional formatting. It is not shown here but stays in the file.',
	'review.grid.hiddenNotice':
		'This sheet is hidden in Excel. It is still in the file and is masked as well.',
	'review.grid.error': 'The table could not be displayed. It is shown as text.',
	'review.grid.loads': 'Loading rows …',
	'review.header.sideBySide.grid': 'Original and result, cell by cell – scroll together',
	'review.page.original': 'Original, page {n} of {total}',
	'review.masking.button': 'Masking: {kind}, {places} – change',
	'review.zoom.small': 'Zoom out',
	'review.zoom.larger': 'Zoom in',
	'review.zoom.value': '{percent} %',
	'review.zoom.pageWidth': 'Fit page width',
	'review.zoom.button': '{value} – fit page width on/off',
	'review.zoom.width': 'Width',
	'review.header.sideBySide': 'Original and result, paragraph by paragraph – scroll together',
	'review.header.sideBySide.page': 'Original and result, page by page',
	'review.column.original': 'Original',
	'review.column.result': 'What the file will look like',
	'review.keyboard':
		'Reach codes with Tab, Enter opens the menu. Alt+N jumps to the next open question, Alt+M adds a spot. Ctrl+Z takes back the last change. Holding the space bar shows the original.',
	'review.loads': 'Loading the file …',
	'review.updated': 'updating …',
	'review.file.running': 'This file is still being checked …',
	'review.file.error': 'This file could not be checked: {reason}',
	'review.file.expired':
		'This file is no longer loaded. Detection only keeps documents in memory for a while.',
	'review.file.unavailable':
		'The stored copy of this file can no longer be read. Please choose the original again.',
	'review.file.chooseOriginal': 'Choose original',
	'review.problem.title': 'Not checked',
	'review.file.cancelled': 'Detection of this file was cancelled.',
	'review.file.retry': 'Try again',
	'review.file.remove': 'Remove file',
	'review.file.retryError': 'Detection could not be restarted just now.',
	'review.file.removeError': 'The file could not be removed just now.',
	'review.file.extractionChanged':
		'The file was read again and its text has changed. Your decisions only still apply where the spots stayed the same.',
	'review.us':
		'This looks like a document from the US. US numbers such as account and tax numbers are only detected reliably when the US is switched on.',
	'review.us.yes': 'Switch on US and detect again',
	'review.us.no': 'Not needed',
	'review.redetect': 'Detect again',
	'review.redetect.text': {
		one: 'Something about detection has changed since this file was checked ({was}). Detecting again uses the stored copy; your decisions stay, codes and invented names may change.',
		other:
			'Something about detection has changed for {n} files since they were checked ({was}). Detecting again uses the stored copies; your decisions stay, codes and invented names may change.'
	},
	'review.redetect.error': 'Detection could not be restarted just now.',
	'review.redetect.languages': 'document languages',
	'review.redetect.second_opinion': 'second opinion',
	'review.redetect.ocr_engine': 'text recognition',
	'review.redetect.ner': 'recognition model',
	'review.redetect.vocabulary': 'own names, terms or patterns',
	'review.error.load': 'This file could not be loaded right now.',
	'review.error.apply':
		'The masking could not be calculated right now. What is shown here is not up to date.',
	'review.again': 'Try again',
	'review.reviewBar': 'Review',
	'review.reviewBar.collapse': 'Collapse panel',
	'review.reviewBar.expand': 'Expand panel',
	'review.open.title': {
		zero: 'All reviewed.',
		one: 'One spot needs your attention',
		other: '{n} spots need your attention'
	},
	'review.other.open': {
		one: 'Something is still open in one other file.',
		other: 'Something is still open in {n} other files.'
	},
	'review.other.done': {
		one: 'The other file has no open questions.',
		other: 'The other {n} files have no open questions.'
	},
	'review.acceptAi': 'Accept all AI suggestions',
	'review.similar': 'Similar questions',
	'review.similar.mask': 'Mask all',
	'review.similar.keep': 'Keep all',
	'review.similar.masked': { one: 'One place masked.', other: '{n} places masked.' },
	'review.similar.kept': {
		one: 'One place stays as it is.',
		other: '{n} places stay as they are.'
	},
	'review.aiResolved': 'Resolved by the local AI',
	'review.notice.open': {
		one: 'One open spot will be masked when saving.',
		other: '{n} open spots will be masked when saving.'
	},
	'review.notice.done': 'All spots reviewed',
	'review.questionsOpen': { one: 'One question open', other: '{n} questions open' },
	'review.save': { one: 'Save file', other: 'Save all {n} files' },
	'review.save.short': { one: 'Save', other: 'Save all {n}' },
	'review.save.some': 'Save {n} of {total} files',
	'review.save.some.short': 'Save {n} of {total}',
	'review.saveAgain': 'Save again',
	'review.accepted': { one: 'One decision accepted.', other: '{n} decisions accepted.' },
	'review.undone': 'Last change taken back.',
	'review.undo': 'Undo',
	'uploader.title': 'Drag more documents here',
	'uploader.text': {
		one: 'They are added to the file and checked with the same masking.',
		other: 'They are added to the {n} files and checked with the same masking.'
	},
	'uploader.formats': 'PDF, Word, Excel, CSV, text, photos and scans',
	'uploader.added': {
		one: 'One file added – it is being checked now.',
		other: '{n} files added – they are being checked now.'
	},

	// saved
	'save.dialog': 'Choose where to create a new folder for the protected files',
	'save.other': 'Save to another folder …',
	'save.running': 'Saving …',
	'save.locked.running': 'Saving is possible as soon as detection has finished.',
	'save.locked.nothing': 'There is no file to save yet.',
	'save.locked.expired': 'Reload the expired originals first.',
	'save.locked.unavailable': 'Choose the originals of the unreadable files first.',
	'save.error': 'Saving did not work. Nothing was saved.',
	'save.error.export': '»{name}« could not be saved safely. Nothing was saved.',
	'save.error.target': 'The target folder could not be written to. Please choose another folder.',
	'save.error.expired': 'Some originals are no longer loaded. Please reload them first.',
	'save.error.unavailable':
		'The stored copy of some files can no longer be read. Please choose the original.',
	'save.error.running': 'Detection is still running.',
	'save.error.ready': 'Local processing is not ready right now. Please try again in a moment.',
	'save.selectFolder': 'Choose another folder',
	'save.reimport': 'Reload',
	'save.tag': 'protected',
	'save.cloud': 'Saved. The folder is synced – so the masked copies are in the cloud as well.',

	// saved (Board “4 · Saved”)
	'saved.title': { zero: 'Nothing to save', one: 'One file saved', other: '{n} files saved' },
	'saved.complete': 'Review complete',
	'saved.today': '{files} saved today at {time}',
	'saved.on': '{files} saved on {day} at {time}',
	'saved.filesTab': 'Reviewed files',
	'saved.restoreTab': 'Restore AI reply',
	'saved.in': 'Saved in',
	'saved.openFile': 'Open the masked copy of “{name}” in the default viewer',
	'saved.download': 'Download',
	'saved.downloadFile': 'Download “{name}” to Downloads',
	'saved.downloadAll': 'Download all',
	'saved.downloadZip': 'Save all masked copies to Downloads as a ZIP',
	'saved.downloaded': 'Saved “{name}” to Downloads.',
	'saved.downloadError': 'Could not save to Downloads. Check permissions and available space.',
	'saved.copyText': 'Copy “{name}” as text',
	'saved.textCopied': 'The masked text is in the clipboard.',
	'saved.copyError': 'Could not copy the text of the copy.',
	'saved.openError': 'Could not open the file in the default viewer.',
	'saved.unavailable':
		'The saved copy is unavailable. Check its location or save the review again.',
	'saved.fileChanged': 'The copy has changed since review. Save the reviewed version again.',
	'saved.pages': { one: '1 page', other: '{n} pages' },
	'saved.sheets': { one: '1 sheet', other: '{n} sheets' },
	'saved.places': { zero: 'No spots', one: 'One spot', other: '{n} spots' },
	'saved.fact.extent': 'Length',
	'saved.fact.masked': 'Masked',
	'saved.fact.decisions': 'Decisions',
	'saved.fact.notices': 'Notes',
	'saved.fact.label': 'Result',
	'saved.withCodes': 'Pseudonymised with codes',
	'saved.details': 'Details of “{name}”',
	'saved.downloadHelp':
		'Choose Download to save a copy to Downloads. You can also download multiple files together as a ZIP.',
	'saved.fileHelp': 'Click a filename to open the masked copy in the default viewer.',
	'saved.again': 'Edit again',
	'saved.openFolder': 'Open folder',
	'saved.folderError': 'The folder could not be opened.',
	'saved.list': 'Saved files',
	'saved.notSaved': 'Not saved',
	'saved.notSaved.text': 'There is no masked copy of these files.',
	'saved.unchanged': 'Nothing to mask – no copy needed',
	'saved.fromImage': 'Text from the image',
	'saved.fallback': 'Saved as text – code in the image not reliably readable',
	'saved.asText': 'Saved as text – not safely possible in the original format',
	'saved.scanTextLayer': 'Scan painted over, with text layer',
	'saved.picturePages': { one: 'one page saved as an image', other: '{n} pages saved as images' },
	'saved.removedPictures': { one: 'one picture removed', other: '{n} pictures removed' },
	'saved.removedPictures.workbook': {
		one: 'one picture or chart removed',
		other: '{n} pictures and charts removed'
	},
	'saved.openPictures': { one: 'one picture not checked', other: '{n} pictures not checked' },
	'saved.blackenedCodes': {
		one: 'one unreadable code redacted',
		other: '{n} unreadable codes redacted'
	},
	'saved.byYou': { one: 'one decided by you', other: '{n} decided by you' },
	'saved.byAi': { one: 'one resolved by the local AI', other: '{n} resolved by the local AI' },
	'saved.inDoubt': { one: 'one masked when in doubt', other: '{n} masked when in doubt' },
	'saved.report': 'Save review report',
	'saved.report.title': 'Save review report',
	'saved.report.ok': 'Review report saved.',
	'saved.report.error': 'The review report could not be saved.',
	'saved.reimport': 'Reloading originals …',
	'saved.newImported': {
		one: 'One original reloaded – it is being checked now.',
		other: '{n} originals reloaded – they are being checked now.'
	},
	'saved.missing': {
		one: 'One original is still missing: {names}',
		other: '{n} originals are still missing: {names}'
	},
	'saved.newImportError': 'The originals could not be reloaded.',
	'saved.dialog.originals': 'Choose originals to reload',
	'saved.changed':
		'The original has changed since it was first loaded. Your decisions only still apply where the spots stayed the same.',
	'saved.sinceSaving': 'Changed since saving',
	'saved.sinceSaving.text':
		'The files in the folder show the saved version. “Save again” puts the new copies in a separate folder and keeps the earlier files.',
	'saved.earlier': 'Earlier saves',
	'saved.report.short': 'Review report',
	'saved.openFolder.short': 'Open folder',
	'returnPath.description':
		'Paste a reply containing codes or invented names from your masked files. unname replaces them with their original values.',
	'returnPath.description.text':
		'Paste a reply containing codes or invented names from the masked text. unname replaces them with their original values.',
	'returnPath.example': 'Show example',
	'returnPath.exampleReply': 'Please send the invoice to {name}.',
	'returnPath.title': 'Restore names in an AI reply',
	'returnPath.input': 'Reply from the AI',
	'returnPath.placeholder': 'Paste the reply from the AI here …',
	'returnPath.insert': 'Paste from clipboard',
	'returnPath.go': 'Restore names',
	'returnPath.empty': 'There is no text on the clipboard.',
	'returnPath.file': 'Or drag a file from the AI here – Word, Excel, Markdown, text',
	'returnPath.selectFile': 'Choose file',
	'final.irreversible.title': 'Permanently masked',
	'final.irreversible.text':
		'The real names are no longer in these files and cannot be restored. That is why there is nothing to translate back here.',
	'final.irreversible.copied':
		'The real names are no longer in the masked text. That is why a reply to it cannot be translated back.',
	'final.level3.title': 'Anonymous – not recoverable',
	'final.level3.text':
		'All details have been replaced, including places and dates, and the residual risk check found nothing more. There is nothing to translate back here.',

	// copied text
	'copied.complete': 'Masking complete',
	'copied.today': '{title} copied today at {time}',
	'copied.on': '{title} copied on {day} at {time}',
	'copied.tab': 'Copied text',
	'copied.version': 'Version',
	'copied.masked': 'Masked',
	'copied.original': 'Original',
	'copied.copy': 'Copy masked text',
	'copied.inDoubt': {
		one: '{places}, one of them in doubt',
		other: '{places}, {n} of them in doubt'
	},
	'copied.allInDoubt': {
		one: 'One place masked when in doubt',
		other: '{n} places masked when in doubt'
	},
	'copied.missing':
		'No text is stored for this entry. Newly copied texts appear here, masked and in the original.',

	// review report (`#lib/export/entryreport.ts`) – with technical terms
	'report.title': 'Review report',
	'report.file': 'Review report – {title}',
	'report.entry': 'Entry',
	'report.entry.title': 'Title',
	'report.entry.created': 'Created',
	'report.entry.saved': 'Saved',
	'report.entry.generated': 'Created with',
	'report.entry.version': 'unname {version} ({profile})',
	'report.masking': 'Masking',
	'report.masking.kind': 'Method',
	'report.masking.style': 'Replacement style',
	'report.masking.categories': 'Categories',
	'report.masking.level': 'Protection level (derived)',
	'report.result': 'Result',
	'report.result.masked': 'Masked spots',
	'report.result.byYou': 'Decided by you',
	'report.result.byAi': 'Resolved by the local AI',
	'report.result.inDoubt': 'Masked on saving without a decision',
	'report.result.keep': 'Deliberately kept in plain text',
	'report.result.byHand': 'Added by hand',
	'report.result.corrected': 'Boundary corrected',
	'report.residualRisk': 'Residual risk check',
	'report.residualRisk.clear': 'no conspicuous combination of characteristics',
	'report.residualRisk.warning': 'Finding – {classes}',
	'report.residualRisk.not_run': 'not run',
	'report.residualRisk.failed': 'could not be evaluated',
	'residualRisk.date_time': 'dates and times',
	'residualRisk.amount_quantity': 'amounts and quantities',
	'residualRisk.reference_number': 'article, contract and case numbers',
	'residualRisk.location_region': 'places and regions',
	'residualRisk.rare_term': 'rare technical terms or job titles',
	'report.noLabel': 'no label',
	'report.files': 'Files',
	'report.file.notSaved': 'not saved',
	'report.file.unchanged': 'nothing to mask – no copy',
	'report.file.pdf': {
		one: 'PDF check: one page rendered',
		other: 'PDF check: {n} pages rendered'
	},
	'report.file.checksum': 'SHA-256',
	'report.file.audit': 'Audit entry',
	'report.notice.heuristic':
		'The residual risk check is a heuristic and does not replace a human assessment.',
	'report.notice.original': 'The originals were not changed; new files were saved.',
	'report.notice.content':
		'This report contains no original values, replacements or text excerpts.',
	'report.notice.changed':
		'The original of »{name}« was reloaded and had changed since it was first loaded.',

	// Ablegen
	'dropzone.title': 'Drag files here',
	'dropzone.text':
		'One or several at once. The originals stay unchanged – protection always goes into a new copy.',
	'dropzone.files': 'Choose files',
	'dropzone.folder': 'Whole folder',
	'dropzone.formats': 'PDF, Word, Excel, CSV, text, photos and scans (up to 50 MB per file)',
	'dropzone.release': 'Release to add',
	'dropzone.locked': 'Adding files is not possible right now',
	'dropzone.further': 'Drag more documents here',
	'dropzone.dialog.files': 'Choose files to protect',
	'dropzone.dialog.folder': 'Choose a folder to protect',
	'dropzone.dialog.filter': 'Readable files',
	'dropzone.accept': 'Taking over files …',
	'dropzone.queued': {
		one: 'Queued – the file starts as soon as detection is ready …',
		other: '{n} files queued – they start as soon as detection is ready …'
	},
	'dropzone.queued.expire':
		'Detection could not start, so the queued files were not taken over. Please add them again once it is ready.',
	'dropzone.noFiles': 'The selection contained no file that can be protected.',
	'dropzone.skipped': {
		one: 'One file in the folder was skipped (different format).',
		other: '{n} files in the folder were skipped (different format).'
	},
	'dropzone.shortened': 'More than {max} files – only the first {max} are included.',
	'dropzone.error': 'The files could not be taken over. Please try again.',
	'dropzone.fewSpace':
		'Little free disk space ({free}). The app keeps an encrypted copy of each file until the entry is deleted.',
	'dropzone.allRejected': {
		one: 'The file was not accepted.',
		other: 'None of the {n} files was accepted.'
	},
	'dropzone.locked.starts': 'Detection is still getting ready – it will start in a moment.',
	'dropzone.locked.failure':
		'Local processing is not responding right now. New documents are locked until then.',
	'dropzone.locked.outside': 'Only possible in the app – nothing is processed here.',
	'dropzone.locked.setup':
		'Set up the detection models first – after that everything stays on this device.',

	// files and detection
	'file.done': 'Done',
	'file.waits': 'waiting',
	'file.running': 'checking',
	'file.error': 'failed',
	'file.pages': { one: 'One page', other: '{n} pages' },
	'file.found': { one: 'One spot found', other: '{n} spots found' },
	'file.questions': {
		zero: 'no questions',
		one: 'One spot needs your attention',
		other: '{n} need your attention'
	},
	'detection.previousFound': 'Found so far',

	// models and components
	'component.needed': 'required',
	'component.recommended': 'recommended',
	'component.installed': 'installed',
	'component.reviewed': '{size} downloaded',
	'component.loads': '{percent} % of {size}',
	'component.waits': 'waiting ({size})',
	'component.skipped': 'not selected',

	// Dialoge
	'dialog.confirm.title': 'Are you sure?',

	// settings (framework)
	'settingsDialog.title': 'Settings',
	'settingsDialog.appearance': 'Appearance',
	'settingsDialog.appearance.light': 'Light',
	'settingsDialog.appearance.dark': 'Dark',
	'settingsDialog.appearance.system': 'System',
	'settingsDialog.appLanguage': 'App language',
	'settingsDialog.appLanguage.explanation':
		'Controls the interface and the review report. Detection follows the language of each document.',

	// settings dialog
	'settings.general': 'General',
	'settings.general.description': 'Language, appearance and app updates.',
	'settings.masking': 'Masking',
	'settings.masking.description':
		'Default for everything new – can be changed any time in the preview.',
	'settings.languages': 'Document languages',
	'settings.languages.description': 'Which languages and countries documents are checked for.',
	'settings.secondOpinion': 'Second opinion (AI)',
	'settings.secondOpinion.description': 'A small AI model helps where detection is uncertain.',
	'settings.names': 'Names & terms',
	'settings.names.description': 'Your own name lists, terms and patterns – saveable as templates.',
	'settings.history': 'History',
	'settings.history.description': 'How long history entries are kept.',
	'settings.table': 'Translation table',
	'settings.table.description':
		'One shared table for all entries – the basis for translating back.',
	'settings.models': 'Models & storage',
	'settings.models.description': 'What is installed on this device – and where it came from.',
	'settings.technical': 'Technical',
	'settings.technical.description': 'For troubleshooting and support.',
	'settings.about': 'About unname',
	'settings.about.description':
		'unname finds and masks personal data in text and documents on your device.',
	'settings.about.pii': 'What is personal data?',
	'settings.about.definition':
		'Personal data is information that can identify someone. A name or an email address might be enough. Sometimes it takes several clues together to work out who someone is. PII stands for “personally identifiable information”.',
	'settings.about.verb': 'lives in',
	'settings.about.reversible':
		'unname replaces details with invented names or consistent codes. You can restore the originals as long as the mappings remain in your translation table.',
	'settings.about.irreversible':
		'You can replace details with placeholders or dots, or remove them entirely. unname saves no mapping for these changes. You cannot restore the original values from the copy.',
	'settings.about.workflow': 'From document to protected copy',
	'settings.about.read': 'Read the text',
	'settings.about.read.text':
		'Open a file or paste text. For photos and scans, optical character recognition (OCR) reads the text in the image.',
	'settings.about.detect': 'Find personal details',
	'settings.about.detect.text':
		'Rules recognise patterns such as email addresses and IBANs. A local AI model uses the surrounding words to find people, companies and places. You can add your own name lists and search patterns.',
	'settings.about.review': 'Check the matches',
	'settings.about.review.text':
		'You choose what to mask. Places stay visible by default. In the example, we also selected the Places category. Check the preview and manually mark anything the app missed.',
	'settings.about.save': 'Save a copy',
	'settings.about.save.text':
		'Your original stays unchanged. Absolute anonymisation selects all categories. unname also checks the copy for remaining clues such as dates and amounts.',
	'settings.about.local': 'What stays on your device?',
	'settings.about.offline':
		'After setup, unname works offline. The app never sends your text or documents to a server or an AI service.',
	'settings.about.storage':
		'unname encrypts the copies of your original files in History and the separate translation table. If you save a file in a synced folder, your cloud service may upload it.',
	'settings.about.warning': 'Check before sharing',
	'settings.about.limits':
		'unname can miss personal data and cannot guarantee anonymity. Even without a name, a rare occupation and a small town together can identify someone and reveal sensitive information about them.',
	'settings.about.responsibility':
		'Review the finished copy. You are responsible for what you share.',
	'settings.about.technical': 'Technical details',
	'settings.about.project': 'Project and consulting',
	'settings.about.project.text':
		'unname is free and open source. If the app helps you, support the project with a star on GitHub.',
	'settings.about.star': 'Open unname on GitHub',
	'settings.about.consulting.text':
		'Giorgi Lomidze develops unname and advises law firms and small businesses that want to use AI with confidential documents.',
	'settings.about.consulting': 'Consulting at giolom.de',
	'settings.about.openFailed': 'Could not open the page.',
	'settings.about.license': 'License and source code',
	'settings.about.copyright': '© 2026 unname contributors',
	'settings.about.license.terms':
		'You may redistribute and modify unname under the GNU Affero General Public License, version 3 only (AGPL-3.0-only). unname comes without warranty.',
	'settings.about.source': 'Source code for version {version} on GitHub',
	'settings.about.license.full': 'Read the full license',
	'settings.about.rules': 'Rules and context',
	'settings.about.rules.text':
		'Microsoft Presidio and custom rules use regular expressions (regex), check digits and nearby words. For example, “Phone” before a number helps distinguish it from an order number.',
	'settings.about.models': 'Local language models',
	'settings.about.models.text':
		'GLiNER (urchade/gliner_multi_pii-v1) looks for people, companies and places. It processes long texts in overlapping sections and runs on the CPU using ONNX Runtime. spaCy checks parts of speech and can take over detection. The optional second opinion uses a fine-tuned version of intfloat/multilingual-e5-small to assess uncertain matches.',
	'settings.about.vault': 'Codes and encryption',
	'settings.about.vault.text':
		'unname generates codes using a local key and HMAC-SHA256. This gives the same name the same code each time. To restore the original, the app needs the translation table, which it encrypts with AES-256-GCM.',
	'settings.never': 'never',
	'settings.follows': 'coming soon',
	'settings.bundled': 'included',

	'settings.general.language.text': 'Menus, hints and the audit report appear in this language.',
	'settings.general.language.more': 'More languages coming',
	'settings.general.language.notice':
		'The app language does not change how documents are checked – a German document is still recognised as German in the English app.',
	'settings.general.toLanguages': 'Go to document languages →',
	'settings.general.release': 'Screen sharing',
	'settings.general.release.title': 'Hide window from screen sharing',
	'settings.general.release.text':
		'The window is then left out of screenshots and shared screens. Not every recording app respects this – do not rely on it alone in video calls.',
	'settings.general.release.error': 'The setting could not be applied.',

	'settings.masking.example': 'What it looks like',
	'settings.masking.example.sentence': 'Ms {name} from {place} paid {company} on {date}.',
	'settings.masking.example.company': 'Gruber Timber',
	'settings.masking.example.alias.name': 'Petra Lang',
	'settings.masking.example.alias.place': 'Graz',
	'settings.masking.example.alias.company': 'Lehner Joinery',
	'settings.masking.example.alias.date': '12 May 2026',

	'settings.languages.detect': 'Detect the language of each paragraph automatically',
	'settings.languages.detect.text':
		'Mixed documents too: German and English paragraphs are each checked with the rules, stop words and language model of their own language. Off: one language per document.',
	'settings.languages.scope': 'Applies to everything detected from now on.',
	'settings.languages.packages': 'Language packs',
	'settings.languages.packages.text':
		'Name detection is multilingual. A language pack adds sentence splitting, stop and suspicion words, date formats, placeholders and invented names in its language.',
	'settings.languages.package.de': 'Deutsch',
	'settings.languages.package.en': 'English',
	'settings.languages.de':
		'Sentence splitting (spaCy, small), stop and suspicion words, month names including »Jänner«, text recognition deu',
	'settings.languages.en':
		'Sentence splitting (spaCy, small), stop and suspicion words, month names, text recognition eng',
	'settings.languages.review': 'Check documents in {language}',
	'settings.languages.last': 'At least one language stays switched on.',
	'settings.languages.installed': 'installed',
	'settings.languages.loads': 'loading ({percent}%)',
	'settings.languages.load': 'Download language pack …',
	'settings.languages.continue': 'Resume',
	'settings.languages.missing':
		'Pack missing – until it is here, another language model splits these paragraphs.',
	'settings.languages.onlyFile':
		'Model downloads are switched off. You can install a model package under Models & storage.',
	'settings.languages.countries': 'Countries for numbers and IDs',
	'settings.languages.countries.text':
		'Choose countries for phone numbers, tax IDs and bank details. You can check for US numbers even in a German invoice.',
	'settings.languages.countries.last': 'At least one country stays switched on.',
	'settings.country.DE': 'Germany',
	'settings.country.AT': 'Austria',
	'settings.country.CH': 'Switzerland',
	'settings.country.UK': 'United Kingdom',
	'settings.country.US': 'USA',
	'settings.languages.placeholder':
		'Placeholders and invented names in the language of the document',
	'settings.languages.placeholder.text':
		'An English document gets [Company], a German one [Firma]. Off: everything in the language of the app. Codes such as <<PERSON_…>> are the same in all languages.',

	'settings.secondOpinion.switch': 'Second opinion on uncertain spots',
	'settings.secondOpinion.text':
		'A small model on this device assesses spots where detection is uncertain. Every decision stays visible and can be reversed.',
	'settings.secondOpinion.scope': 'Applies to everything detected from now on.',
	'settings.secondOpinion.model': 'Model',
	'settings.secondOpinion.model.text':
		'Classifier with four fixed answers: person, company or product, place, term.',
	'settings.secondOpinion.missing':
		'Not installed – until then, uncertain spots appear as questions without an assessment.',
	'settings.secondOpinion.load': 'Download model …',
	'settings.secondOpinion.policy': 'How much the AI decides on its own',
	'settings.secondOpinion.policy.suggest': 'Nothing – suggestions only',
	'settings.secondOpinion.policy.suggest.text':
		'You decide every uncertain spot yourself. The AI shows its guess on each question; »Accept all AI suggestions« accepts them all at once.',
	'settings.secondOpinion.policy.protect': 'Mostly mask (recommended)',
	'settings.secondOpinion.policy.protect.text':
		'When the AI clearly recognises a name, a company or a place, it masks the spot itself. It keeps only what stood out through its capital letters alone and is an ordinary term with at least 80 % confidence. Everything else is your call. With »Absolute anonymisation« it keeps nothing on its own.',
	'settings.secondOpinion.policy.protect_and_keep': 'Mask and keep',
	'settings.secondOpinion.policy.protect_and_keep.text':
		'Like »Mostly mask« – and the AI also leaves other ordinary words such as technical terms unmasked when it is at least {percent} % sure. Fewer questions, but if it is wrong, a name stays visible.',
	'settings.secondOpinion.reviewerTitle': 'How the reviewer works',
	'settings.secondOpinion.reviewer.1':
		'Detection finds names, companies and places. Anything it only suspects becomes a question – two capitalised words that no list knows, for example.',
	'settings.secondOpinion.reviewer.2':
		'The model reads each question with a little text before and after it and picks one of four fixed answers. It writes no text and sends nothing – it runs only on this device.',
	'settings.secondOpinion.reviewer.3':
		'Whatever it decides on its own under your setting appears under »Resolved by the local AI« and can be reversed with one click. The review report counts it separately.',
	'settings.secondOpinion.reviewer.4':
		'Whatever stays open is masked when saving – protection wins when in doubt.',

	'settings.models.total': {
		one: 'One component on this device',
		other: '{n} components on this device'
	},

	// Load models (initial setup)
	'setup.pageTitle': 'Set up',
	'setup.eyebrow': 'First start',
	'setup.title': 'Set up once – then everything stays on this device.',
	'setup.text':
		'The recognition models are too large for the app download. They are downloaded once now. Nothing is uploaded – no documents, no usage data.',
	'setup.list.selection': 'What should go on this device?',
	'setup.list.load': 'Downloading',
	'setup.list.install': 'Installing',
	'setup.total': 'Total {size}',
	'setup.done': '{done} of {total} done',
	'setup.checksum': 'Every file is checked against its checksum – deviations are discarded.',
	'setup.fromFile': 'No internet allowed? Install a model package from a file',
	'setup.start': 'Download {size}',
	'setup.onlyFile': 'Model downloads are switched off',
	'setup.ready': 'The required detection models are installed.',
	'setup.ready.starting': 'Detection is starting – just a moment.',
	'setup.ready.background': 'The rest keeps downloading in the background.',
	'setup.ready.all': 'Everything downloaded.',
	'setup.loads': 'Downloading …',
	'setup.loads.text':
		'Detection starts once the selected detection models are installed. Cancelling keeps what has already been downloaded.',
	'setup.installs': 'Installing model package …',
	'setup.installs.text':
		'Every file is checked first. If one does not match, nothing is installed.',
	'setup.cancel': 'Cancel',
	'setup.getStarted': 'Get started',
	'setup.later': 'Set up later',
	'setup.toTheSelection': 'Back to selection',
	'setup.whatWasLoaded': 'What exactly is loaded',
	'setup.network':
		'You can work offline after setup. New models only arrive when you ask for them.',

	'models.ner': 'Name recognition',
	'models.ner.text':
		'Finds names, companies and places – in all languages. GLiNER multi-PII, as ONNX.',
	'models.de': 'German',
	'models.de.text': 'Sentence splitting and fallback recognition for German documents (spaCy).',
	'models.en': 'English',
	'models.en.text': 'Sentence splitting and fallback detection for English documents (spaCy).',
	'models.language': 'Language',
	'models.language.text': 'Sentence splitting and fallback detection',
	'models.ocr': 'Text recognition for photos and scans',
	'models.ocr.text': 'Reads text from images and scanned PDFs (Tesseract, deu and eng).',
	'models.ocr.text.system':
		'Reads text from images and scanned PDFs with Apple Vision. Part of macOS, nothing to download.',
	'models.ocr.preparation': 'Preparing text recognition (one time only)',
	'models.classifier': 'Second opinion',
	'models.classifier.text':
		'Assesses uncertain spots: name, company, place or term. Small classifier, as ONNX. Optional.',
	'models.needed': 'required',
	'models.required': 'required',
	'models.notUsed': 'not used here',
	'models.notUsed.text':
		'This device has too little memory for it or could not load the model. A smaller model looks for names.',
	'models.line.installed': 'installed',
	'models.line.started': 'Interrupted at {percent}% of {size}',
	'models.line.skipped': 'not selected',
	'models.line.reviewed': '{size} downloaded',
	'models.line.percent': '{percent} % of {size}',
	'models.line.verify': 'checking …',
	'models.line.review': 'installing …',
	'models.line.error': 'failed',
	'models.line.waits': 'waiting ({size})',
	'models.state.installed': 'installed',
	'models.state.missing': 'missing',
	'models.state.partial': 'interrupted',
	'models.state.queued': 'waiting',
	'models.state.downloading': 'downloading',
	'models.state.verifying': 'installing',
	'models.state.installing': 'installing',
	'models.state.failed': 'failed',
	'models.state.cancelled': 'cancelled',
	'models.source': 'Source',
	'models.source.lang': 'Where models are downloaded from',
	'models.source.huggingface': 'Hugging Face (default)',
	'models.source.github': 'GitHub',
	'models.source.own': 'Own server …',
	'models.source.file': 'File only, no internet',
	'models.source.address': 'Address of your own server',
	'models.source.accept': 'Apply',
	'models.source.applied': 'Address applied. Models will be downloaded from there from now on.',
	'models.source.pending': 'This address is not in use yet. Apply it before you download anything.',
	'models.source.bundle': 'included',
	'models.source.local': 'development environment',
	'models.source.system': 'built into the system',
	'models.network':
		'For model downloads, the app connects only to this source when you request it. Model checksums are fixed in the signed app. If a file differs, it is discarded.',
	'models.checksums.notice':
		'Fixed revision and SHA-256 per file are part of the signed app. ONNX and model data only – no pickle, no executable formats.',
	'models.checksums.on': 'Show list of checksums',
	'models.checksums.from': 'Hide list of checksums',
	'models.package': 'Install model package from file …',
	'models.package.dialog': 'Choose model package',
	'models.package.filter': 'Model package (ZIP)',
	'models.package.done': 'Model package installed.',
	'models.notAvailable': 'The models cannot be shown right now.',
	'models.existing.withoutDownload': 'shipped with the app or available locally',
	'models.existing.reviewed': 'All checksums verified. Last checked on {date}.',
	'models.existing.unreviewed': 'confirmed by checksum',
	'models.review': 'Check now',
	'models.review.ok': 'All models match their checksums.',
	'models.review.deviation': {
		one: 'One model did not match its checksum and was removed: {names}.',
		other: '{n} models did not match their checksums and were removed: {names}.'
	},
	'models.load': 'Download',
	'models.continue': 'Resume',
	'models.remove': 'Remove',
	'models.removed': '{name} removed.',
	'models.remove.title': 'Remove {name}?',
	'models.remove.text': 'The files are deleted from this device.',
	'models.remove.sequence.setup':
		'Without this component nothing is detected any more – adding files stays locked until it is downloaded again.',
	'models.remove.sequence.loadNew':
		'You can download it again at any time or install it from a package file.',
	'models.remove.ja': 'Remove',
	'models.error.general': 'That did not work just now.',
	'models.error.busy': 'A download or check is already running.',
	'models.error.onlyFile':
		'Model downloads are switched off. Choose a source or install a model package.',
	'models.error.server':
		'The server address is invalid. Only https:// without credentials is allowed.',
	'models.error.host': 'The source redirected to a server that is not allowed. Nothing was loaded.',
	'models.error.network':
		'The source cannot be reached or the connection dropped. Trying again resumes where it stopped.',
	'models.error.source': 'The source does not have this file. Try another source.',
	'models.error.checksum':
		'A file did not match its checksum and was discarded. None of it was installed.',
	'models.error.cancelled': 'Cancelled. What has been loaded stays for the next attempt.',
	'models.error.disk': 'The files could not be saved. Is there enough free space?',
	'models.error.package': 'This is not a model package.',
	'models.error.packageIncomplete': 'Files are missing from the model package.',
	'models.error.packageEmpty': 'The package contains no models for this app version.',

	'settings.names.notice': 'A list is older than a week',
	'settings.names.notAvailable': 'Names & terms cannot be loaded right now.',
	'settings.names.listen': 'Known names',
	'settings.names.listen.text':
		'Are found reliably – even where automatic detection fails, for example in »Tischlerei Josef Brandstetter e.U.«.',
	'settings.names.people': 'People',
	'settings.names.companies': 'Companies',
	'settings.names.num': { one: 'One name', other: '{n} names' },
	'settings.names.configured': 'From the nightly export',
	'settings.names.current': 'up to date',
	'settings.names.stale': 'please update',
	'settings.names.no': 'No list yet. A CSV, JSON or text file with one name per line is enough.',
	'settings.names.encrypted': 'Stored encrypted on this device.',
	'settings.names.add': 'Add list',
	'settings.names.new.people': 'List of people …',
	'settings.names.new.companies': 'List of companies …',
	'settings.names.update': 'Update now',
	'settings.names.dialog': 'Choose a name list',
	'settings.names.dialog.update': 'Choose »{name}« again',
	'settings.names.filter': 'Name list (CSV, JSON, text)',
	'settings.names.added': 'List added.',
	'settings.names.updated': 'Lists updated.',
	'settings.names.remove': 'Remove {name}',
	'settings.names.remove.title': 'Remove list?',
	'settings.names.remove.text':
		'The names from »{name}« are no longer searched for specifically. The file itself stays where it is.',
	'names.state.today': 'As of today, {time}',
	'names.state.yesterday': 'As of yesterday, {time}',
	'names.state.days': { one: 'As of one day ago', other: 'As of {n} days ago' },

	'settings.kind': 'Kind of detail',
	'settings.kind.PERSON': 'Name',
	'settings.kind.ORGANIZATION': 'Company',
	'settings.kind.LOCATION': 'Place',
	'settings.kind.CUSTOMER_NUMBER': 'Customer number',
	'settings.kind.CASE_NUMBER': 'Case number',
	'settings.kind.OTHER': 'Other',
	'settings.placeholder.PERSON': '[Name]',
	'settings.placeholder.ORGANIZATION': '[Company]',
	'settings.placeholder.LOCATION': '[Place]',
	'settings.placeholder.CUSTOMER_NUMBER': '[Customer number]',
	'settings.placeholder.CASE_NUMBER': '[Case number]',
	'settings.placeholder.OTHER': '[Detail]',

	'settings.terms': 'Own terms',
	'settings.terms.text':
		'Words that should always be masked – project or product names, for example.',
	'settings.terms.as': 'as {kind}',
	'settings.terms.remove': 'Remove {term}',
	'settings.terms.new': 'New term',
	'settings.terms.placeholder': 'Add a term …',
	'settings.terms.add': 'Add',

	'settings.pattern': 'Own patterns',
	'settings.pattern.text':
		'For numbers with a fixed structure. The app does not accept a pattern that would match almost any text.',
	'settings.pattern.becomes': 'becomes {placeholder}',
	'settings.pattern.use': 'Use {name}',
	'settings.pattern.remove': 'Remove {name}',
	'settings.pattern.new': 'Add pattern',
	'settings.pattern.name': 'Name',
	'settings.pattern.expression': 'Pattern (regular expression)',
	'settings.pattern.expression.notice': 'For example POL-\\d{6,8} for »POL-4471920«.',
	'settings.pattern.add': 'Add pattern',

	'settings.try': 'Try it out',
	'settings.try.example':
		'We reviewed claim SCH-2026-00417 under policy POL-4471920 for Project Falcon.',
	'settings.try.none': 'No match.',
	'settings.try.match': {
		one: 'One match – this is how the sentence would be masked.',
		other: '{n} matches – this is how the sentence would be masked.'
	},

	'settings.template': 'Template',
	'settings.template.text':
		'Save terms, patterns and the masking default together and share them with your team. Name lists stay on this device.',
	'settings.template.without': 'No template',
	'settings.template.example': '{title} (example)',
	'settings.template.save': 'Save as …',
	'settings.template.export': 'Export',
	'settings.template.import': 'Import',
	'settings.template.save.title': 'Save as template',
	'settings.template.save.text':
		'The current terms, patterns and masking default are saved under this name.',
	'settings.template.save.go': 'Save',
	'settings.template.name': 'Template name',
	'settings.template.saved': 'Template »{title}« saved.',
	'settings.template.standardTitle': 'My template',
	'settings.template.export.dialog': 'Save template',
	'settings.template.exported': 'Template saved.',
	'settings.template.import.dialog': 'Choose template',
	'settings.template.import.filter': 'unname template (YAML)',
	'settings.template.imported': 'Template read in and selected.',
	'settings.template.replace.title': 'Choose template?',
	'settings.template.replace.text':
		'The terms and patterns of the template replace the current ones.',
	'settings.template.replace.terms': {
		zero: 'There are no own terms yet.',
		one: 'One own term will be replaced.',
		other: '{n} own terms will be replaced.'
	},
	'settings.template.replace.pattern': {
		zero: 'There are no own patterns yet.',
		one: 'One own pattern will be replaced.',
		other: '{n} own patterns will be replaced.'
	},
	'settings.template.replace.listen': 'Name lists stay as they are.',
	'settings.template.replace.ja': 'Choose template',

	'settings.history.retention': 'Delete history entries automatically',
	'settings.history.days': { one: 'after one day', other: 'after {n} days' },
	'settings.history.text':
		'The entry is deleted together with its file list and the stored copies of the originals. The mappings stay in the shared translation table – so older AI replies can still be translated back. Names in the history come from the type of document, never from personal names.',
	'settings.history.clear': 'Clear history …',
	'settings.history.clear.title': 'Clear history?',
	'settings.history.clear.text': 'All entries disappear from the sidebar.',
	'settings.history.clear.sequence1': {
		one: 'One entry is deleted with its file list and the stored copies of the originals.',
		other: '{n} entries are deleted with their file lists and the stored copies of the originals.'
	},
	'settings.history.clear.sequence2': 'Saved files in the target folders stay unchanged.',
	'settings.history.clear.sequence3':
		'The translation table stays: AI replies can still be translated back.',
	'settings.history.clear.ja': 'Clear history',
	'settings.history.cleared': 'History cleared.',
	'settings.history.space': 'Space used',
	'settings.history.space.value': {
		one: '{size} for one entry',
		other: '{size} for {n} entries'
	},
	'settings.history.space.free': '{free} free on the drive',
	'settings.history.space.text':
		'Each entry keeps an encrypted copy of its originals with their text and detection, so it can be reopened at any time. The retention period also deletes the stored originals; “Delete entry” frees the space at once.',
	'settings.history.space.error': 'The space used could not be determined just now.',

	'settings.table.notAvailable': 'The translation table is not available right now.',
	'settings.table.mappingCount': { one: 'One', other: '{n}' },
	'settings.table.entries': { one: 'one entry', other: '{n} entries' },
	'settings.table.mappings': {
		one: 'mapping from {entries}',
		other: 'mappings from {entries}'
	},
	'settings.table.protected': 'Encrypted on this device',
	'settings.table.protected.date': 'Encrypted on this device with the key from {date}',
	'settings.table.text':
		'Everything uses the same table. That is why »Translate back« recognises codes from every entry in your history – and the same name gets the same code everywhere.',
	'settings.table.retention': 'Delete unused mappings',
	'settings.table.months': { one: 'after one month', other: 'after {n} months' },
	'settings.table.keep': 'Take it to another device',
	'settings.table.keep.text': 'Table and key as a password-protected backup',
	'settings.table.backup': 'Export backup',
	'settings.table.import': 'Import',
	'settings.table.new': 'Start over',
	'settings.table.new.text': 'A new key or an empty table makes all previous codes unreadable.',
	'settings.table.key': 'New key …',
	'settings.table.clear': 'Clear table …',
	'settings.table.key.title': 'Create a new key?',
	'settings.table.key.text': 'The previous key and the table are deleted.',
	'settings.table.key.ja': 'Create new key',
	'settings.table.key.done': 'New key created.',
	'settings.table.clear.title': 'Clear table?',
	'settings.table.clear.text': 'All mappings are deleted; the key stays.',
	'settings.table.clear.ja': 'Clear table',
	'settings.table.clear.done': 'Translation table cleared.',
	'settings.table.sequence.codes':
		'Codes in earlier outputs and AI replies can no longer be translated back.',
	'settings.table.sequence.mappings': {
		zero: 'The table is already empty.',
		one: 'One mapping is lost.',
		other: '{n} mappings are lost.'
	},
	'settings.table.sequence.newCodes': 'From now on, the same name gets a different code.',
	'settings.table.sequence.sameCodes':
		'The same name keeps getting the same code – only the mapping is gone.',
	'settings.table.backup.title': 'Export backup',
	'settings.table.backup.text':
		'The backup contains the table and the key, so real names. Without this password it cannot be opened – not even by us.',
	'settings.table.backup.go': 'Save backup …',
	'settings.table.backup.dialog': 'Save backup',
	'settings.table.backup.saved': 'Backup saved.',
	'settings.table.import.title': 'Import backup',
	'settings.table.import.text': 'Enter the password of the backup, then choose the file.',
	'settings.table.import.sequence1': 'The key and table on this device are replaced by the backup.',
	'settings.table.import.sequence2': {
		one: 'One mapping that exists only on this device is lost.',
		other: '{n} mappings that exist only on this device are lost.'
	},
	'settings.table.import.go': 'Choose file and import …',
	'settings.table.import.dialog': 'Choose backup',
	'settings.table.import.filter': 'unname backup',
	'settings.table.import.done': {
		one: 'Backup imported: one mapping.',
		other: 'Backup imported: {n} mappings.'
	},
	'settings.table.password': 'Password',
	'settings.table.password.notice': 'At least {n} characters.',
	'settings.table.password.repeat': 'Repeat password',
	'settings.table.password.unequal': 'The two passwords are different.',

	'settings.technical.detection': 'Detection',
	'settings.technical.gliner': 'GLiNER multi-PII (all languages)',
	'settings.technical.spacy': 'spaCy ({name}) as the German fallback',
	'settings.technical.unknown': 'not reported yet',
	'settings.technical.sentences': 'Sentence splitting',
	'settings.technical.sentences.value': 'spaCy (de)',
	'settings.technical.ocr': 'Text recognition in images',
	'settings.technical.ocr.value': 'Tesseract (deu, eng)',
	'settings.technical.ocr.tesseract': 'Tesseract {version} (deu, eng)',
	'settings.technical.ocr.vision': 'Apple Vision (revision {revision}), macOS {os} ({build})',
	'settings.technical.ocr.vision.short': 'Apple Vision',
	'settings.technical.ocr.missing': 'not available',
	'settings.technical.ocr.missing.program': 'not available, the program is missing',
	'settings.technical.ocr.missing.languages': 'not available, the language data is missing',
	'settings.technical.local': 'Local processing',
	'settings.technical.local.ready': 'Ready on this device',
	'settings.technical.local.not': 'not ready',
	'settings.technical.state.ready':
		'Version {version}, PID {pid}, port {port}, reachable only via 127.0.0.1.',
	'settings.technical.state.ready.socket':
		'Version {version}, PID {pid}, no port – reachable only via a private socket in the app container.',
	'settings.technical.state.restart': '{reason} A restart is running.',
	'settings.technical.state.failure': '{reason} No further automatic attempt is running.',
	'settings.technical.state.starting': 'Process started, handshake still pending.',
	'settings.technical.state.stopped': 'Process stopped deliberately.',
	'settings.technical.basis': 'Based on',
	'settings.technical.basis.value': 'unname {version} based on Presidio (MIT)',
	'settings.technical.diagnostics': 'Copy diagnostic report',
	'settings.technical.copied': 'Diagnostic report copied – without content from documents.',
	'settings.technical.developer': 'Developer mode',
	'settings.technical.process': 'Process',
	'settings.technical.restarts': 'Restarts',
	'settings.technical.protocol': 'Protocol',
	'settings.technical.service': 'Service',
	'settings.technical.device': 'Device',
	'settings.technical.worker': 'Document workers',

	'settings.error.general': 'That did not work just now. Please try again.',
	'settings.error.noConnection':
		'Local processing is not responding right now – the change was not saved.',
	'settings.error.notSaved': 'The change could not be saved.',
	'settings.error.passwordShort': 'The password needs at least 10 characters.',
	'settings.error.passwordLong': 'The password is too long.',
	'settings.error.passwordWrong':
		'The password does not match – or the file was changed. Nothing was replaced.',
	'settings.error.backupInvalid': 'The file is not an unname backup.',
	'settings.error.listFormat':
		'The file needs a unique name column (such as »Name«) or a list of names.',
	'settings.error.listEmpty': 'The file contains no name.',
	'settings.error.listKind': 'Name lists can be CSV, JSON or text.',
	'settings.error.encoding': 'The file is not UTF-8 text.',
	'settings.error.tooLarge': 'The file is too large.',
	'settings.error.tooMany': 'These are too many entries.',
	'settings.error.unreadable': 'The file could not be read.',
	'settings.error.write': 'The file could not be saved there.',
	'settings.error.termShort': 'A term needs at least 3 characters.',
	'settings.error.patternInvalid': 'This is not a valid pattern.',
	'settings.error.patternEmpty': 'The pattern also matches an empty spot.',
	'settings.error.patternSlow':
		'The pattern is too expensive to evaluate and could stall detection.',
	'settings.error.patternWide': 'The pattern matches almost any text. Please make it narrower.',
	'settings.error.templateInvalid': 'The file is not a valid unname template.',
	'settings.error.templateVersion': 'This template comes from a different version.',
	'settings.error.templateExample':
		'An example template already has this name. Please choose another one.',

	// Menu bar and notification
	'notice.done.title': 'unname',
	'notice.done.text': { one: 'One file checked', other: '{n} files checked' },
	'menu.about': 'About unname',
	'menu.settings': 'Settings …',
	'menu.services': 'Services',
	'menu.hide': 'Hide unname',
	'menu.hideOther': 'Hide Others',
	'menu.showAll': 'Show All',
	'menu.finish': 'Quit unname',
	'menu.dropzone': 'File',
	'menu.selectFiles': 'Choose Files …',
	'menu.selectFolder': 'Choose Folder …',
	'menu.closeWindow': 'Close Window',
	'menu.edit': 'Edit',
	'menu.revoke': 'Undo',
	'menu.repeat': 'Redo',
	'menu.cut': 'Cut',
	'menu.copy': 'Copy',
	'menu.insert': 'Paste',
	'menu.selectAll': 'Select All',
	'menu.window': 'Window',
	'menu.inDock': 'Minimise',
	'menu.zoom': 'Zoom',
	'menu.fullscreen': 'Full Screen',
	'menu.help': 'Help',
	'menu.showHelp': 'Show Tips'
};
