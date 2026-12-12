# Shelf: a small note-keeping service (toy requirements for rehearsals)

A service that keeps short text notes. It is reached over the network at one address and
keeps its data while it runs. Restarts may lose data unless a milestone says otherwise.

## Milestone 1: keep notes

- R-1 A client can add a note with a title of 1 to 80 characters and a body of 0 to 2000 characters.
  The service answers with the note's identifier.
- R-2 A client can read one note by its identifier, and list every note, newest first.
- R-3 A note with an empty title, or a title or body that is too long, is refused, and nothing is stored.
- R-4 Reading an identifier that does not exist says that it does not exist.
- R-5 The service has a page for people: it lists notes and has a form to add one. The page shows
  a loading state, an empty state, an error state and a success state, and works on narrow and wide screens.

## Milestone 2: safe retries

- R-6 A client may send a request key with an add. Adding again with the same request key and the same
  content stores nothing new and answers with the first note's identifier.
- R-7 Adding with a request key already used for different content is refused, and nothing is stored.
- R-8 A client can add several notes in one request. Either every note in it is stored, or none is.

## Milestone 3: history

- R-9 A client can change a note's title or body. Every change makes a new revision. Earlier revisions
  are never changed or removed.
- R-10 A client can list a note's revisions, oldest first, and read any revision.
- R-11 Removing a note hides it from the list and from reads, but its revisions stay readable.
- R-12 Notes and revisions survive a restart of the service.
