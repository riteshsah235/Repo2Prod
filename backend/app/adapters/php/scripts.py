"""PHP programs Repo2Prod runs inside the sandbox, and the service and tests it generates."""

# Lists the functions one file defines. Run once per file, so a file that exits stays harmless.
INTROSPECT_PHP = r"""<?php
$file = $argv[1];
$before = get_defined_functions()['user'];
ob_start();
try {
    require_once getcwd() . '/' . $file;
} catch (Throwable $e) {
    ob_end_clean();
    echo json_encode(['file' => $file, 'error' => get_class($e) . ': ' . substr($e->getMessage(), 0, 300)]);
    exit(0);
}
ob_end_clean();
$out = [];
foreach (array_diff(get_defined_functions()['user'], $before) as $name) {
    $fn = new ReflectionFunction($name);
    if (realpath($fn->getFileName()) !== realpath(getcwd() . '/' . $file)) {
        continue;
    }
    $doc = (string) $fn->getDocComment();
    $params = [];
    foreach ($fn->getParameters() as $p) {
        $type = $p->getType();
        $docType = preg_match('/@param\s+(\S+)\s+\$' . $p->getName() . '\b/', $doc, $m) ? $m[1] : '';
        $params[] = [
            'name' => $p->getName(),
            'type' => $type ? (string) $type : '',
            'doc' => $docType,
            'optional' => $p->isOptional(),
            'variadic' => $p->isVariadic(),
            'byref' => $p->isPassedByReference(),
        ];
    }
    $out[] = [
        'file' => $file,
        'name' => $fn->getName(),
        'params' => $params,
        'returns' => $fn->getReturnType() ? (string) $fn->getReturnType() : '',
        'doc' => trim(preg_replace('/^\s*(\/\*\*|\*\/|\*)\s?/m', '', $doc)),
    ];
}
echo json_encode(['file' => $file, 'functions' => $out]);
"""

NORM_PHP = r"""
if (!class_exists('R2pUnrecordable')) {
    class R2pUnrecordable extends Exception {}
}

if (!function_exists('r2p_norm')) {
    function r2p_norm($value, int $depth = 0) {
        if ($depth > 20) {
            throw new R2pUnrecordable('too deep');
        }
        if ($value === null || is_bool($value) || is_int($value) || is_string($value)) {
            return $value;
        }
        if (is_float($value)) {
            if (!is_finite($value)) {
                throw new R2pUnrecordable('non-finite number');
            }
            return $value;
        }
        if (is_array($value)) {
            $out = [];
            foreach ($value as $k => $v) {
                $out[$k] = r2p_norm($v, $depth + 1);
            }
            return $out;
        }
        if ($value instanceof JsonSerializable) {
            return r2p_norm($value->jsonSerialize(), $depth + 1);
        }
        if ($value instanceof stdClass) {
            return r2p_norm((array) $value, $depth + 1);
        }
        throw new R2pUnrecordable('cannot record a ' . get_debug_type($value));
    }
}

if (!function_exists('r2p_json')) {
    function r2p_json($value): string {
        return json_encode($value, JSON_PRESERVE_ZERO_FRACTION | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
    }
}
"""

HARNESS_PHP = r"""<?php
__NORM__
$cases = json_decode(file_get_contents('.r2p/cases.json'), true);
$out = [];
foreach ($cases as $c) {
    $record = $c;
    try {
        ob_start();
        require_once getcwd() . '/' . $c['file'];
        ob_end_clean();
    } catch (Throwable $e) {
        ob_end_clean();
        $out[] = $record + ['ok' => false, 'crashed' => true, 'error' => 'LoadError', 'message' => substr($e->getMessage(), 0, 200)];
        continue;
    }
    $args = array_map(fn ($p) => $c['args'][$p], $c['order']);
    try {
        ob_start();
        $first = r2p_norm(call_user_func_array($c['func'], $args));
        $second = r2p_norm(call_user_func_array($c['func'], $args));
        ob_end_clean();
        $record += ['ok' => true, 'result' => $first, 'raw' => r2p_json($first), 'deterministic' => r2p_json($first) === r2p_json($second)];
    } catch (R2pUnrecordable $e) {
        ob_end_clean();
        $record += ['ok' => false, 'crashed' => true, 'error' => 'Unrecordable', 'message' => $e->getMessage()];
    } catch (Throwable $e) {
        ob_end_clean();
        $record += ['ok' => false, 'error' => get_class($e), 'message' => substr($e->getMessage(), 0, 200)];
    }
    $out[] = $record;
}
file_put_contents('.r2p/golden.json', json_encode($out, JSON_PRESERVE_ZERO_FRACTION));
$ok = count(array_filter($out, fn ($r) => $r['ok']));
echo "$ok/" . count($out) . " calls returned a value\n";
"""

# A dependency-free test runner: prints TAP and exits non-zero on any failure.
RUNNER_PHP = r"""
$GLOBALS['r2p_tests'] = [];

function r2p_test(string $name, callable $fn): void {
    $GLOBALS['r2p_tests'][$name] = $fn;
}

function r2p_close($expected, $actual): bool {
    if (is_float($expected) || is_float($actual)) {
        return is_numeric($actual) && is_numeric($expected)
            && abs($actual - $expected) <= 1e-9 * max(1.0, abs($expected));
    }
    if (is_array($expected)) {
        if (!is_array($actual) || count($actual) !== count($expected)) {
            return false;
        }
        foreach ($expected as $k => $v) {
            if (!array_key_exists($k, $actual) || !r2p_close($v, $actual[$k])) {
                return false;
            }
        }
        return true;
    }
    return $expected === $actual;
}

function r2p_assert(bool $ok, string $message): void {
    if (!$ok) {
        throw new AssertionError($message);
    }
}

function r2p_run(): void {
    $failed = 0;
    $n = 0;
    foreach ($GLOBALS['r2p_tests'] as $name => $fn) {
        $n++;
        try {
            ob_start();
            $fn();
            ob_end_clean();
            echo "ok $n - $name\n";
        } catch (Throwable $e) {
            ob_end_clean();
            $failed++;
            echo "not ok $n - $name\n#   " . get_class($e) . ': ' . $e->getMessage() . "\n";
        }
    }
    echo "1..$n\n# tests $n, failures $failed\n";
    exit($failed ? 1 : 0);
}
"""

SERVICE_PHP = r"""<?php
// HTTP service generated by Repo2Prod. No dependencies: run it with FrankenPHP (the Docker
// image) or `php -S 0.0.0.0:8080 service/index.php`. Each POST /run/<function> route calls one
// function from the original code with the JSON body as arguments; GET /health is the check.
declare(strict_types=0);

__REQUIRES__
__NORM__

const R2P_ROUTES = [
__ROUTES__
];

function r2p_handle(string $method, string $path, string $body): array {
    if ($path === '/health') {
        return [200, ['status' => 'ok']];
    }
    $route = R2P_ROUTES[$path] ?? null;
    if ($route === null) {
        return [404, ['error' => 'not found']];
    }
    if ($method !== 'POST') {
        return [405, ['error' => 'use POST with a JSON body']];
    }
    if (strlen($body) > 1000000) {
        return [413, ['error' => 'body too large']];
    }
    $input = trim($body) === '' ? [] : json_decode($body, true);
    if (!is_array($input) || (array_is_list($input) && $input !== [])) {
        return [400, ['error' => 'the body must be a JSON object']];
    }
    $missing = array_values(array_diff($route['required'], array_keys($input)));
    if ($missing) {
        return [400, ['error' => 'missing fields: ' . implode(', ', $missing)]];
    }
    $args = [];
    foreach ($route['params'] as $name) {
        if (!array_key_exists($name, $input)) {
            break;
        }
        $args[] = $input[$name];
    }
    try {
        ob_start();
        $result = r2p_norm(call_user_func_array($route['func'], $args));
        ob_end_clean();
        return [200, ['result' => $result]];
    } catch (Throwable $e) {
        ob_end_clean();
        return [400, ['error' => $e->getMessage()]];
    }
}

if (PHP_SAPI !== 'cli') {
    $path = parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH) ?: '/';
    [$status, $payload] = r2p_handle($_SERVER['REQUEST_METHOD'] ?? 'GET', $path, (string) file_get_contents('php://input'));
    http_response_code($status);
    header('Content-Type: application/json');
    echo r2p_json($payload);
}
"""
