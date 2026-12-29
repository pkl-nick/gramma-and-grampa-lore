# Grandparents Download

A new question every 3 days for Gramma and Grandpa. They tell the story out loud and see their words appear as they speak. Every story makes the next question fit them better, and bit by bit their timeline fills in: what happened, what changed them, and what they learned.

| Who | Address | What is there |
|---|---|---|
| Gramma | `https://HER-NAME.azurewebsites.net` | Today's question, one big button, her Storybook, your photos going by |
| Grandpa | `https://HIS-NAME.azurewebsites.net` | The same, for him |
| The family | either address, plus `/chat` | Ask anything about their lives, and get her take, his take, or both |
| You | either address, plus `/admin` | Photos, what you know about them, the daily email, their timelines |

## Try it on your own computer

No Azure needed. Everything is thrown away when you stop it.

```powershell
python -m pip install -r requirements-dev.txt
```

```powershell
python -m tests.support.demo
```

Open <http://localhost:8000> for their pages and <http://localhost:8000/admin> for yours. The chat is at <http://localhost:8000/chat>. The microphone is real, the transcription is not: for as long as it hears a voice, it types out a made-up story.

## How it works

1. **The question.** They have three days for each one, unless you change it on your page, and the first email says until when. A second one, on the last day, asks for any last thoughts. Then a new card comes, whether they answered or not. Gramma's cards are written for her from everything she has told so far, your notes, and what is still missing from her timeline. Until there are stories to build on, she gets the starter cards in `app/copilot/prompts.py`.
2. **The story.** The browser sends the sound over a WebSocket to `gpt-live-transcribe`, and the words come back while she talks. The browser keeps the whole recording until the server says it is saved, so a dropped connection or a restart costs nothing. After three quiet minutes a story saves itself. **Undo the last part** takes out what they said last, **Fix the words** opens the text to put a name right, and **I'd rather type** is for a day without talking. **Play**, next to every story on the admin page, plays the whole story in their own voice, all its parts one after the other. **Delete and tell it again**, on a story in the Storybook or on the admin page, brings its question back so it can be told from the beginning; until then it waits at the top of the Storybook. What they take out or change is kept, and can be put back.
3. **The notes.** While she talks, the transcription already knows the names and places from your notes and her earlier stories. A minute after a story, `gpt-6.1-terra` reads it once more next to everything known about her and puts misheard words right. It can only swap a few words, never rewrite, it leaves alone what they fixed by hand, and what was heard first is kept. Then it writes its title and summary and notes the people, places, dates and turning points.
4. **The next questions.** `gpt-6-luna` picks the earlier stories worth going back to, and `gpt-6.2-sol` writes the coming cards. Some go deeper, some open something new.
5. **The chat.** `gpt-6.1-terra` answers the family from the stories. At the top you choose whose take a conversation is about: hers, his, or both, each on their own; **New chat** lets you choose again. Under an answer are the sentences it rests on, with a link that marks them in the story and a **Play** button for just that part of the recording (`app/services/clips.py` works out where it is). It reads all of them while they fit; after about a month of long stories it first picks the ones that matter to the question. The two apps share one storage account, so either address can ask either of them. Nothing said in the chat is kept.

Their pages follow the text size set on their iPhone. At the large ones only the words grow, the photos make room, and the question and the button stay in view.

Everything is kept as files in one Blob container: a JSON document per day, the recordings, the photos, and the notes made from them. There is no database and no ChromaDB. ChromaDB keeps its data in SQLite, and App Service's permanent disk is a network share where SQLite's file locking is unreliable. Two people with one story a day also stay small enough for a model to read the notes itself, and choosing what to ask next takes judgment, not similarity search.

## Set it up in Azure

The commands are for PowerShell. Sign in to your own subscription first (`az login`).

### 1. Names

```powershell
$group = "grandparents"; $region = "westus3"
$gramma = "HER-NAME"; $grandpa = "HIS-NAME"
$openai = "YOUR-OPENAI-RESOURCE"; $storage = "yourstoragename"
az group create --name $group --location $region
```

`$gramma = "janedoe"` becomes `janedoe.azurewebsites.net`. Azure gives an app one such name and has no `www.` version, so two names means two apps. The name already says whose site it is, so the pages are simply `/stories`, `/chat` and `/admin` on both. They run the same code on the same plan, share one storage account, and each sends only its own person's email.

### 2. Azure OpenAI

Pick a region that has all four models as Global Standard: **West US 3**, **Central US** or **Canada Central**. East US has no `gpt-live-transcribe`, and East US 2 is missing two of the others. ([Region table](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-region-availability), checked in December 2026. Your quota there is something only your subscription can tell you.)

Give the deployments the same names as the models:

| Deployment | Version | Used for | How often |
|---|---|---|---|
| `gpt-live-transcribe` | 2026-07-28 | Their words, live | While they talk |
| `gpt-6-luna` | 2026-09-22 | Picking earlier stories to go back to | Once per story, from the ninth on |
| `gpt-6.1-terra` | 2026-10-26 | Notes and summaries, and the family's chat | Once per story, and for every question in the chat |
| `gpt-6.2-sol` | 2026-11-17 | Writing the questions | Once per story |

```powershell
az cognitiveservices account create --name $openai --resource-group $group --location $region --kind AIServices --sku S0 --custom-domain $openai
$models = @{ "gpt-6-luna" = "2026-09-22"; "gpt-6.1-terra" = "2026-10-26"; "gpt-6.2-sol" = "2026-11-17" }
foreach ($model in $models.Keys) {
  az cognitiveservices account deployment create --name $openai --resource-group $group --deployment-name $model --model-name $model --model-version $models[$model] --model-format OpenAI --sku-name GlobalStandard --sku-capacity 200
}
```

Deploy `gpt-live-transcribe` in the portal and take the capacity it suggests, because the quota page gives no number for it.

A personal subscription usually starts with less than a company's: [250K tokens a minute](https://learn.microsoft.com/en-us/azure/foundry/openai/quotas-limits) for each text model in Tier 1. The 200K asked for here is more than two people need. The custom domain is there because the app signs in with its own identity instead of a key.

### 3. Storage, plan and the two apps

```powershell
az storage account create --name $storage --resource-group $group --location $region --sku Standard_LRS --allow-blob-public-access false
az appservice plan create --name grandparents-plan --resource-group $group --location $region --is-linux --sku B1
foreach ($app in $gramma, $grandpa) {
  az webapp create --name $app --resource-group $group --plan grandparents-plan --runtime "PYTHON:3.13" --https-only true --assign-identity "[system]" --startup-file "python -m uvicorn asgi:application --host 0.0.0.0 --port 8000 --no-access-log"
  az webapp config set --name $app --resource-group $group --always-on true --web-sockets-enabled true
}
```

> **Create the apps with these commands, not in the portal.** The portal now adds random characters to a new app's address (`janedoe-a1b2c3.westus3-01.azurewebsites.net`), and that [cannot be changed afterwards](https://learn.microsoft.com/en-us/azure/app-service/reference-dangling-subdomain-prevention). Check the `defaultHostName` that `az webapp create` prints. If a name is taken, pick another before going on.

Keep the startup command as it is. The app must run as **one process**, because recordings in progress live in its memory.

### 4. What the apps may use

```powershell
$openaiId = az cognitiveservices account show --name $openai --resource-group $group --query id --output tsv
$storageId = az storage account show --name $storage --resource-group $group --query id --output tsv
foreach ($app in $gramma, $grandpa) {
  $identity = az webapp identity show --name $app --resource-group $group --query principalId --output tsv
  az role assignment create --assignee-object-id $identity --assignee-principal-type ServicePrincipal --role "Cognitive Services OpenAI User" --scope $openaiId
  az role assignment create --assignee-object-id $identity --assignee-principal-type ServicePrincipal --role "Storage Blob Data Contributor" --scope $storageId
}
```

New roles can take a few minutes to work.

### 5. Settings

```powershell
foreach ($app in $gramma, $grandpa) {
  az webapp config appsettings set --name $app --resource-group $group --output none --settings AZURE_OPENAI_ENDPOINT="https://$openai.openai.azure.com" STORAGE_ACCOUNT_NAME=$storage GRAMMA_ADDRESS="$gramma.azurewebsites.net" GRANDPA_ADDRESS="$grandpa.azurewebsites.net" SCM_DO_BUILD_DURING_DEPLOYMENT=true
}
```

Every other setting is explained in [.env.example](.env.example). To run one app for both of them instead, leave out the two `_ADDRESS` settings; their pages are then `/gramma` and `/grandpa`.

### 6. Put the code on both

```powershell
python -m zipfile -c app.zip app asgi.py requirements.txt
foreach ($app in $gramma, $grandpa) { az webapp deploy --name $app --resource-group $group --src-path app.zip --type zip }
```

Do this again after every change. If a page does not open, look in the log: `az webapp log tail --name $gramma --resource-group $group`. Without `STORAGE_ACCOUNT_NAME` the app refuses to start, because its own disk is wiped at every restart and the stories with it.

## Your page

It is at `/admin` on both sites, and it is the same page: the photos and notes are shared. Open it on your phone and add it to your home screen. There is no password, on purpose, so anyone who finds it can use it. Nothing on Gramma's or Grandpa's pages leads there.

- **Photos.** Pick as many as you like at once and keep the page open while they go up. If the connection drops, it tries again by itself, and after a while offers to carry on. A photo that is already there is skipped, so you can pick a whole album again and only the new ones are added. Photos are made small on your phone first, which also leaves out where they were taken. Add iPhone photos from the iPhone itself: most Windows browsers cannot open its HEIC files. The ones from the last week come by first, then the others in a different order every day.
- **Usage.** Plots of the visits, the minutes recorded, the time of day and the pages they open, for the last week, month or longer. They leave out the family's own devices, which are the ones that have opened this page, until you ask for everyone. A recording always counts, whoever made it.
- **Devices and the full log,** folded up under the plots, for when something is wrong. Which devices opened the pages, what they opened, and whether the microphone started, was blocked or heard nothing. Give a device a name to tell Gramma's from yours. It shows their time zone and which devices share a connection, never an address: the page is open to anyone.
- **Born in.** Turns "when I was nine" into a place on the timeline and shows which years are still empty.
- **What you know.** Type it, or tap the button and talk: what you say is saved by itself when you stop, up to two hours at a time. Seeds the questions, and gets names spelled right when they say them. A question may repeat something you wrote, so leave out secrets.
- **Never ask about.** One subject per line.
- **Current question.** You can pick a different one until it has been emailed or answered.
- **Stories.** Everything told so far, with a button to delete one so it can be told again.
- **Coming up.** The next cards.
- **Timeline.** Everything their stories have filled in, by decade, with a link to each story.

## The email

It comes from your own Gmail, so they see your name and a reply reaches you.

1. Turn on 2-Step Verification for your Google account, then make an app password at <https://myaccount.google.com/apppasswords> ([Google's instructions](https://support.google.com/accounts/answer/185833)).
2. In the Azure portal, open each app's **Settings > Environment variables** and add `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` and `SENDER_NAME` (the name they know you by).
3. On your page, fill in their email address and the time (Mountain Time, where they live; the `TIMEZONE` setting changes it), then **Save**. **Send the email now** sends the current question right away: to the address you saved it is the real one, and to any other address in the box it is a test that does not count. **Days for each question** is how long they have, from 1 to 30; the page shows when the next one goes out.

There are two for each question, both at that time where they live: one on its first day, and one on its last day that asks for any last thoughts, also when they have told their story. With one day for each question there is only the first. An email goes out up to six hours late if the app was down, and the first one not at all when they have already told their story. The button in it opens that day's question. If they open it days later, it still does, until that question has been answered.

Changing your Google password ends the app password. Make a new one and replace the setting.

**Texts** are optional and go through [Twilio](https://www.twilio.com/docs/messaging/compliance/a2p-10dlc): fill in the three `TWILIO_` settings and a field for their mobile number appears on your page. Texting people in the US needs a one-time registration there, which takes about a week. Azure's own texting service is [being retired](https://learn.microsoft.com/en-us/azure/communication-services/acs-retirement-and-breaking-changes-guide).

## On their phone, tablet or computer

1. Open their address once, tap the big button and choose **Allow** for the microphone.
2. **On an iPhone or iPad, do this too, or it asks again every day.** With their page open in Safari, tap the page menu in the address bar (**aA** or a small page icon), then **Website Settings**, and set **Microphone** to **Allow**.
3. After that, typing the first letters of their name in the address bar is enough.
4. For an icon on an iPhone or iPad: **Share > Add to Home Screen**, with **Open as Web App** turned off. As a "web app" it would [ask for the microphone at every launch](https://bugs.webkit.org/show_bug.cgi?id=215884).

I could not try this on a real iPhone or iPad, and the names of the menus differ a little between versions.

## Good to know

- **There is no login**, on any page. Whoever has or guesses their address can read their stories, add to them, use the chat and change what is on the admin page. Search engines are asked to stay away. Keep the code private if you write the real addresses in it.
- **Everything is kept**: the words, the recordings and the photos, under `GrandparentsDownload/` in the storage account. Copy that folder and you have it all.
- **Azure's content filter** may refuse a story about war or violence. The words are kept. Only the title and summary are missing.
- **When something fails**, the app tries again by itself after ten minutes, then twenty, then forty, and so on. If Azure is away while they talk, the recording is kept and its words are filled in later.
- **A deployment slot** would send every email a second time. If you add one, leave the Gmail and Twilio settings out of it.

What it costs per month, at list prices:

| | |
|---|---|
| App Service plan B1 on Linux, for both apps | about $12 |
| Live transcription, 10 minutes a day | about $5 per person |
| Text models | about $3 to $4 per person at first, $7 to $8 after a year of daily stories (estimated, not measured) |
| The chat | a cent or so for a question at first, up to about 10 cents once there are many stories (estimated, not measured) |
| Storage | cents, growing by about 2 GB a month |

## Working on it

For your own Azure resources from your computer, copy `.env.example` to `.env`, give your own account the two roles from step 4, sign in with `az login`, and run:

```powershell
python run.py
```

The daily email never goes out from your computer. All the tests, in about a minute and without Azure:

```powershell
python -m pytest
```

| Where | What |
|---|---|
| `asgi.py`, `app/main/` | The pages and the chat (`routes.py`), the admin page (`family.py`), the live sound (`listen.py`) |
| `app/services/` | What happens: stories, recordings, transcription, notes, questions, the chat, photos, email |
| `app/copilot/prompts.py` | Every prompt, the starter cards and the forms the models fill in |
| `app/copilot/config.py` | Every setting |
| `app/shared_utils/` | Azure sign-in, the model wrapper, storage |
| `app/static/`, `app/templates/` | The pages themselves: made for a phone, a little larger everywhere else |
| `tests/support/` | The stand-ins for Azure, and the demo |
