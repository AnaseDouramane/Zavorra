<?php
// Write down which lines run, and in which class of tests. It is there before any other file.
if (!function_exists('zvHit')) {
    function zvHit(int $number): void
    {
        static $count = [], $last = [], $told = [], $file = null;
        $times = $count[$number] = ($count[$number] ?? 0) + 1;
        $now = hrtime(true);
        if ($times > 50 && $now - $last[$number] < 1000000) {
            return;
        }
        $last[$number] = $now;
        $folder = getenv('ZAVORRA_HITS');
        if (!$folder) {
            return;
        }
        $test = '';
        foreach (debug_backtrace(DEBUG_BACKTRACE_PROVIDE_OBJECT | DEBUG_BACKTRACE_IGNORE_ARGS) as $frame) {
            if (($frame['object'] ?? null) instanceof \PHPUnit\Framework\TestCase) {
                $test = get_class($frame['object']);
            }
        }
        $line = "$number\t$test\n";
        if (isset($told[$line])) {
            return;
        }
        $told[$line] = true;
        $file ??= fopen(tempnam($folder, 'php'), 'a');
        fwrite($file, $line);
    }
}
