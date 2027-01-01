# frozen_string_literal: true

# Write down which lines run, and in which test file. `RUBYOPT` loads this in every process.
if (folder = ENV['ZAVORRA_HITS'])
  told = {}
  count = Hash.new(0)
  last = {}
  file = nil
  process = nil
  $zv_hit = lambda do |number|
    times = count[number] += 1
    now = Process.clock_gettime(Process::CLOCK_MONOTONIC, :microsecond)
    next if times > 50 && now - last[number] < 1000

    last[number] = now
    test = Thread.main[:zv_test]
    if test.nil? && defined?(RSpec) && RSpec.respond_to?(:current_example) && (example = RSpec.current_example)
      path, place = example.id.split('[', 2)
      test = "#{File.expand_path(path)}\t[#{place}"
    end
    if process != Process.pid
      file = File.open(File.join(folder, "rb#{Process.pid}-#{rand(1 << 40)}"), 'a')
      file.sync = true
      process = Process.pid
    end
    line = "#{number}\t#{test}\n"
    next if told[line]

    told[line] = true
    file.write(line)
  end
end
