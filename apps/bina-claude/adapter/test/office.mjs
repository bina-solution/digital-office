// The checkout, as the door's tests hand it to the server they start (its drive is read from there): the one line of
// the tests that names the setting (G127 counts BBOX_ settings until their DGO_ names come, cli-105c).
export const officeEnv = (repo) => ({ BBOX_REPO_HOST: repo });
