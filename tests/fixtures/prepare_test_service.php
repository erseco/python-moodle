<?php
// Ephemeral REST permissions for the disposable python-moodle CI container.
if (PHP_SAPI !== 'cli' || getenv('PY_MOODLE_DISPOSABLE') !== '1') {
    exit(1);
}
define('CLI_SCRIPT', true);
require '/var/www/html/config.php';
require_once $CFG->dirroot . '/webservice/lib.php';
require_once $CFG->libdir . '/enrollib.php';

if ($CFG->wwwroot !== 'http://localhost' || $CFG->dbhost !== 'postgres') {
    throw new RuntimeException('This fixture requires the local Compose test site.');
}

$path = '/tmp/py-moodle-rest.json';
$ws = new webservice();
if (getenv('PY_MOODLE_CLEANUP') === '1') {
    if (is_file($path)) {
        $data = json_decode(file_get_contents($path), true, 512, JSON_THROW_ON_ERROR);
        $service = $ws->get_external_service_by_id($data['serviceid']);
        if ($service && $service->shortname === 'python_moodle_ci_' . $data['suffix']) {
            // Moodle removes the associated authorisation and token too.
            $ws->delete_service($service->id);
            set_config('sendcoursewelcomemessage', $data['welcome'], 'enrol_manual');
        }
        unlink($path);
    }
    exit(0);
}

$studentid = $DB->get_field('user', 'id', ['username' => 'student', 'deleted' => 0], MUST_EXIST);
$roleid = $DB->get_field('role', 'id', ['shortname' => 'student'], MUST_EXIST);
$admin = get_admin();
\core\session\manager::set_user($admin);
$suffix = bin2hex(random_bytes(8));
$expires = time() + 20 * MINSECS;
umask(0077);
$file = fopen($path, 'x');
if (!$file) {
    throw new RuntimeException('Could not create the private CI service file.');
}

$serviceid = null;
$welcome = get_config('enrol_manual', 'sendcoursewelcomemessage');
$welcome = $welcome === false ? null : $welcome;
try {
    $serviceid = $ws->add_external_service((object)[
        'name' => 'python-moodle CI ' . $suffix,
        'shortname' => 'python_moodle_ci_' . $suffix,
        'enabled' => 1,
        'restrictedusers' => 1,
    ]);
    foreach ([
        'enrol_manual_enrol_users',
        'enrol_manual_unenrol_users',
        'core_enrol_get_enrolled_users',
        'core_group_get_course_groups',
        'core_group_create_groups',
        'core_group_get_group_members',
        'core_group_add_group_members',
        'core_group_delete_group_members',
        'core_cohort_create_cohorts',
        'core_cohort_delete_cohorts',
        'core_cohort_get_cohorts',
        'core_cohort_get_cohort_members',
        'core_cohort_add_cohort_members',
        'core_cohort_delete_cohort_members',
        'gradereport_user_get_grade_items',
        'core_completion_get_activities_completion_status',
    ] as $function) {
        $ws->add_external_function_to_service($function, $serviceid);
    }
    $ws->add_ws_authorised_user((object)[
        'externalserviceid' => $serviceid,
        'userid' => $admin->id,
        // Enforce the lifetime on the token. The REST function lookup
        // excludes service-user mappings with a future validuntil.
        'validuntil' => null,
    ]);
    $token = \core_external\util::generate_token(
        EXTERNAL_TOKEN_PERMANENT, $ws->get_external_service_by_id($serviceid), $admin->id,
        context_system::instance(), $expires
    );
    // New courses copy this setting into the manual enrolment instance. The
    // disposable site has no mail transport and must never notify test users.
    set_config('sendcoursewelcomemessage', ENROL_DO_NOT_SEND_EMAIL, 'enrol_manual');
    $data = json_encode([
        'welcome' => $welcome,
        'token' => $token,
        'studentid' => (int)$studentid,
        'roleid' => (int)$roleid,
        'serviceid' => $serviceid,
        'suffix' => $suffix,
    ], JSON_THROW_ON_ERROR);
    if (fwrite($file, $data) !== strlen($data)) {
        throw new RuntimeException('Failed to write the CI service file.');
    }
} catch (Throwable $e) {
    set_config('sendcoursewelcomemessage', $welcome, 'enrol_manual');
    if ($serviceid !== null) {
        $ws->delete_service($serviceid);
    }
    unlink($path);
    throw $e;
} finally {
    fclose($file);
}
